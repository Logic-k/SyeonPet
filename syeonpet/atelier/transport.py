"""Small HTTPS POST transport for the Atelier's fixed external providers.

Only fixed HTTPS endpoints reach this module. DNS is resolved once, public
answers are pinned for the TLS connection, redirects are never followed, and
response sizes and total time are bounded. Proxy, cookie and credential
persistence are deliberately absent.
"""
from __future__ import annotations

import http.client
import errno
import ipaddress
import json
import queue
import select
import socket
import ssl
import threading
import time
from typing import Callable, Mapping
from urllib.parse import urlsplit

from .models import AtelierError, HttpResponse

_DNS_LOCK = threading.Lock()

Transport = Callable[..., HttpResponse]

_CANCEL_POLL_SECONDS = 0.1
_DNS_TIMEOUT_SECONDS = 10.0
_CONNECT_PENDING = {
    errno.EINPROGRESS,
    errno.EWOULDBLOCK,
    errno.EALREADY,
    errno.EINTR,
}
_CONNECT_SUCCESS = {
    0,
    errno.EISCONN,
}
for _name in ("WSAEWOULDBLOCK", "WSAEINPROGRESS", "WSAEALREADY"):
    if hasattr(errno, _name):
        _CONNECT_PENDING.add(getattr(errno, _name))
if hasattr(errno, "WSAEISCONN"):
    _CONNECT_SUCCESS.add(errno.WSAEISCONN)


class AtelierConnectionError(AtelierError):
    """DNS, connection, TLS, or local network failure reaching a provider.

    The request never produced a usable provider response. Callers may use
    this type to stop retrying other providers when the local network itself
    is unreachable.
    """


class AtelierTimeoutError(AtelierConnectionError):
    """The request was sent, but the provider response timed out.

    This stays a connection-error subtype for existing callers, but fallback
    policies can catch it first: another provider may still be healthy.
    """


def _public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        return False
    if ip.version == 4:
        return not any(ip in ipaddress.ip_network(net) for net in (
            "0.0.0.0/8", "192.0.0.0/16", "192.88.99.0/24", "198.18.0.0/15"))
    return (ip in ipaddress.ip_network("2000::/3")
            and ip not in ipaddress.ip_network("2001::/32")
            and ip not in ipaddress.ip_network("2001:db8::/32")
            and ip not in ipaddress.ip_network("2002::/16")
            and ip not in ipaddress.ip_network("3fff::/20"))


def _is_cancelled(cancel: threading.Event | None,
                  cancelled: threading.Event | None = None) -> bool:
    return bool((cancel is not None and cancel.is_set())
                or (cancelled is not None and cancelled.is_set()))


def _resolve_public(host: str, cancel: threading.Event | None = None,
                   deadline: float | None = None) -> list[str]:
    if _is_cancelled(cancel):
        raise AtelierError("요청을 취소했어요.")
    if not _DNS_LOCK.acquire(blocking=False):
        raise AtelierError("외부 AI 주소를 확인하는 중이에요. 잠시 후 다시 시도해 주세요.")
    result: queue.Queue = queue.Queue(maxsize=1)
    release_guard = threading.Lock()
    released = False

    def release_dns_lock() -> None:
        # The caller may abandon a slow daemon lookup. Whoever releases first
        # wins; the late lookup must never unlock a newer DNS operation.
        nonlocal released
        with release_guard:
            if released:
                return
            released = True
        _DNS_LOCK.release()

    def lookup():
        try:
            result.put((socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM), None))
        except Exception as exc:
            result.put((None, exc))
        finally:
            release_dns_lock()

    try:
        threading.Thread(target=lookup, daemon=True, name="atelier-dns").start()
    except BaseException:
        release_dns_lock()
        raise
    dns_deadline = time.monotonic() + _DNS_TIMEOUT_SECONDS
    if deadline is not None:
        dns_deadline = min(dns_deadline, deadline)
    try:
        while True:
            if _is_cancelled(cancel):
                # Leave the daemon lookup to finish on its own, but do not let
                # it hold up a later request.
                release_dns_lock()
                raise AtelierError("요청을 취소했어요.")
            remaining = dns_deadline - time.monotonic()
            if remaining <= 0:
                release_dns_lock()
                raise AtelierConnectionError(
                    "외부 AI 주소 확인이 오래 걸려요. 인터넷 연결을 확인해 주세요.")
            try:
                addresses, error = result.get(
                    timeout=min(_CANCEL_POLL_SECONDS, remaining))
                break
            except queue.Empty:
                continue
    except AtelierError:
        raise
    if _is_cancelled(cancel):
        release_dns_lock()
        raise AtelierError("요청을 취소했어요.")
    if error or not addresses:
        raise AtelierConnectionError(
            "외부 AI 주소를 확인하지 못했어요. 인터넷 연결을 확인해 주세요.") from error
    try:
        ips = [item[4][0].split("%")[0] for item in addresses]
        if not ips or not all(_public_ip(ip) for ip in ips):
            raise AtelierError("안전하지 않은 주소로는 요청을 보낼 수 없어요.")
    except AtelierError:
        raise
    except (ValueError, IndexError, TypeError) as exc:
        raise AtelierConnectionError(
            "외부 AI 주소를 확인하지 못했어요. 인터넷 연결을 확인해 주세요.") from exc
    # Keep DNS order while avoiding repeated attempts to the same address,
    # including different textual forms of one IPv6 address.
    unique_ips = {}
    for ip in ips:
        unique_ips.setdefault(ipaddress.ip_address(ip), ip)
    return list(unique_ips.values())


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """TCP to the vetted address; TLS SNI and Host stay the original domain."""

    def __init__(self, host: str, ip: str | list[str] | tuple[str, ...], timeout: float, *,
                  cancel: threading.Event | None = None,
                  expired: threading.Event | None = None,
                  cancelled: threading.Event | None = None):
        super().__init__(host, port=443, timeout=timeout, context=ssl.create_default_context())
        pinned_ips = (ip,) if isinstance(ip, str) else tuple(ip)
        if not pinned_ips or any(not isinstance(value, str) or not value
                                for value in pinned_ips):
            raise ValueError("at least one pinned IP address is required")
        self._pinned_ips = pinned_ips
        # Backward-compatible singular view for existing diagnostics/callers.
        self._pinned_ip = pinned_ips[0]
        self._cancel = cancel
        self._expired = expired
        self._cancelled = cancelled

    def _check_interrupted(self) -> None:
        if _is_cancelled(self._cancel, self._cancelled):
            raise AtelierError("요청을 취소했어요.")
        if self._expired is not None and self._expired.is_set():
            raise TimeoutError("connect deadline expired")

    def _connect_tcp(self, pinned_ip: str | None = None) -> socket.socket:
        """Connect without letting a stuck TCP handshake hide cancellation.

        A blocking connect can sit in the kernel for many seconds on Windows
        and POSIX. Poll a non-blocking socket instead, checking cancellation,
        the request deadline, and the socket error at a short fixed interval.
        """
        address = self._pinned_ip if pinned_ip is None else pinned_ip
        version = ipaddress.ip_address(address).version
        family = socket.AF_INET6 if version == 6 else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            if self.source_address:
                sock.bind(self.source_address)
            sock.setblocking(False)
            self._check_interrupted()
            error = sock.connect_ex((address, self.port))
            while error == errno.EINTR:
                error = sock.connect_ex((address, self.port))
            if error not in _CONNECT_SUCCESS and error not in _CONNECT_PENDING:
                raise OSError(error, "외부 AI에 연결하지 못했어요.")
            connect_timeout = (self.timeout if isinstance(self.timeout, (int, float))
                               else 60.0)
            deadline = time.monotonic() + max(0.1, float(connect_timeout))
            while error not in _CONNECT_SUCCESS:
                self._check_interrupted()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("connect deadline expired")
                try:
                    _, writable, exceptional = select.select(
                        [], [sock], [sock], min(_CANCEL_POLL_SECONDS, remaining))
                except OSError as exc:
                    if getattr(exc, "errno", None) == errno.EINTR:
                        continue
                    raise
                except ValueError:
                    # The socket was closed by the existing interrupt path.
                    self._check_interrupted()
                    raise OSError("socket closed during connect") from None
                self._check_interrupted()
                if writable:
                    error = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                    if error in _CONNECT_SUCCESS:
                        break
                    if error not in _CONNECT_PENDING:
                        raise OSError(error, "외부 AI에 연결하지 못했어요.")
                elif exceptional:
                    error = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                    if error in _CONNECT_SUCCESS:
                        continue
                    if error not in _CONNECT_PENDING:
                        raise OSError(error, "외부 AI에 연결하지 못했어요.")
            sock.setblocking(True)
            if isinstance(self.timeout, (int, float)):
                sock.settimeout(self.timeout)
            return sock
        except BaseException:
            try:
                sock.close()
            except OSError:
                pass
            raise

    def connect(self):
        """Try each vetted address through TCP and TLS before sending data."""
        last_error: BaseException | None = None
        for pinned_ip in self._pinned_ips:
            sock = None
            try:
                sock = self._connect_tcp(pinned_ip)
                # Make the socket visible to interrupt() before TLS starts.
                self.sock = sock
                self._check_interrupted()
                self.sock = self._context.wrap_socket(
                    sock, server_hostname=self.host, do_handshake_on_connect=False)
                self._check_interrupted()
                self.sock.do_handshake()
                return
            except AtelierError:
                self._close_failed_attempt(sock)
                raise
            except (OSError, http.client.HTTPException) as exc:
                self._close_failed_attempt(sock)
                if _is_cancelled(self._cancel, self._cancelled):
                    raise AtelierError("요청을 취소했어요.") from exc
                if self._expired is not None and self._expired.is_set():
                    raise TimeoutError("connect deadline expired") from exc
                # Only the connection phase retries. Once connect() returns,
                # http.client sends the request body exactly once.
                last_error = exc
            except BaseException:
                self._close_failed_attempt(sock)
                raise
        if last_error is not None:
            raise last_error
        raise OSError("no pinned IP address available")

    def _close_failed_attempt(self, sock: socket.socket | None) -> None:
        try:
            if self.sock is not None:
                self.sock.close()
            elif sock is not None:
                sock.close()
        except OSError:
            pass
        self.sock = None


def post_json(url: str, payload: Mapping, *, headers: Mapping[str, str] | None = None,
              timeout: float = 60.0, cancel: threading.Event | None = None,
              max_response: int = 2_000_000) -> HttpResponse:
    """POST one JSON document to a fixed HTTPS URL, bounded in time and size."""
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.port not in (None, 443):
        raise AtelierError("외부 AI 주소를 확인해 주세요.")
    if cancel is not None and cancel.is_set():
        raise AtelierError("요청을 취소했어요.")
    timeout = max(1.0, min(float(timeout), 150.0))
    deadline = time.monotonic() + timeout
    addresses = _resolve_public(parsed.hostname, cancel, deadline=deadline)
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    request_headers = {"Content-Type": "application/json", "Accept": "application/json",
                       "Cache-Control": "no-store"}
    if headers:
        request_headers.update(headers)
    expired = threading.Event()
    cancelled = threading.Event()
    active_socket: list = [None]
    stop = threading.Event()
    conn = _PinnedHTTPSConnection(parsed.hostname, addresses, timeout,
                                   cancel=cancel, expired=expired,
                                   cancelled=cancelled)

    def interrupt():
        sock = conn.sock or active_socket[0]
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def expire():
        expired.set()
        interrupt()

    def watch_cancel():
        if cancel is not None:
            while not stop.wait(0.05):
                if cancel.is_set():
                    cancelled.set()
                    interrupt()
                    return

    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise AtelierConnectionError(
            "외부 AI에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.")
    timer = threading.Timer(max(0.0, remaining), expire)
    timer.daemon = True
    timer.start()
    watcher = threading.Thread(target=watch_cancel, daemon=True, name="atelier-cancel")
    watcher.start()
    response = None
    request_sent = False
    try:
        if expired.is_set() or time.monotonic() >= deadline:
            raise AtelierConnectionError(
                "외부 AI에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.")
        path = parsed.path + (("?" + parsed.query) if parsed.query else "")
        conn.request("POST", path, body=body, headers=request_headers)
        request_sent = True
        active_socket[0] = conn.sock
        response = conn.getresponse()
        response_headers = {key.lower(): value for key, value in response.getheaders()}
        raw = bytearray()
        while True:
            if time.monotonic() >= deadline:
                expired.set()
                raise TimeoutError
            if cancelled.is_set():
                raise AtelierError("요청을 취소했어요.")
            chunk = response.read1(min(65_536, max_response + 1 - len(raw)))
            if not chunk:
                break
            raw.extend(chunk)
            if len(raw) > max_response:
                raise AtelierError("외부 AI 응답이 너무 커서 안전하게 표시할 수 없어요.")
        if expired.is_set():
            raise TimeoutError
        if cancelled.is_set():
            raise AtelierError("요청을 취소했어요.")
        return HttpResponse(response.status, response_headers, bytes(raw))
    except AtelierError:
        raise
    except (TimeoutError, socket.timeout) as exc:
        if _is_cancelled(cancel, cancelled):
            raise AtelierError("요청을 취소했어요.") from exc
        if request_sent or conn.sock is not None:
            raise AtelierTimeoutError(
                "무료 AI 응답이 오래 걸려요. 잠시 후 다시 시도해 주세요.") from exc
        raise AtelierConnectionError(
            "무료 AI 응답이 오래 걸려요. 잠시 후 다시 시도해 주세요.") from exc
    except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
        if _is_cancelled(cancel, cancelled):
            raise AtelierError("요청을 취소했어요.") from exc
        if expired.is_set():
            if request_sent or conn.sock is not None:
                raise AtelierTimeoutError(
                    "무료 AI 응답이 오래 걸려요. 잠시 후 다시 시도해 주세요.") from exc
            raise AtelierConnectionError(
                "무료 AI 응답이 오래 걸려요. 잠시 후 다시 시도해 주세요.") from exc
        if request_sent or conn.sock is not None:
            # The request may already have reached the provider. Treat this as
            # provider-specific so keyless text can try the next service.
            raise AtelierError(
                "외부 AI 응답을 받지 못했어요. 잠시 후 다시 시도해 주세요.") from exc
        raise AtelierConnectionError(
            "외부 AI에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.") from exc
    finally:
        stop.set()
        timer.cancel()
        if response is not None:
            response.close()
        conn.close()


def get_bytes(url: str, *, headers: Mapping[str, str] | None = None,
              timeout: float = 60.0, cancel: threading.Event | None = None,
              max_response: int = 8 * 1024 * 1024) -> HttpResponse:
    """GET a fixed HTTPS URL with the same DNS pinning, deadline and size bounds."""
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.port not in (None, 443):
        raise AtelierError("외부 AI 주소를 확인해 주세요.")
    if cancel is not None and cancel.is_set():
        raise AtelierError("요청을 취소했어요.")
    timeout = max(1.0, min(float(timeout), 150.0))
    deadline = time.monotonic() + timeout
    addresses = _resolve_public(parsed.hostname, cancel, deadline=deadline)
    request_headers = {"Accept": "image/jpeg, image/png, image/webp;q=0.8, */*;q=0.1"}
    if headers:
        request_headers.update(headers)
    expired = threading.Event()
    cancelled = threading.Event()
    active_socket: list = [None]
    stop = threading.Event()
    conn = _PinnedHTTPSConnection(parsed.hostname, addresses, timeout,
                                   cancel=cancel, expired=expired,
                                   cancelled=cancelled)

    def interrupt():
        sock = conn.sock or active_socket[0]
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def expire():
        expired.set()
        interrupt()

    def watch_cancel():
        if cancel is not None:
            while not stop.wait(0.05):
                if cancel.is_set():
                    cancelled.set()
                    interrupt()
                    return

    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise AtelierConnectionError(
            "외부 AI에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.")
    timer = threading.Timer(max(0.0, remaining), expire)
    timer.daemon = True
    timer.start()
    watcher = threading.Thread(target=watch_cancel, daemon=True, name="atelier-cancel")
    watcher.start()
    response = None
    request_sent = False
    try:
        if expired.is_set() or time.monotonic() >= deadline:
            raise AtelierConnectionError(
                "외부 AI에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.")
        path = parsed.path + (("?" + parsed.query) if parsed.query else "")
        conn.request("GET", path, headers=request_headers)
        request_sent = True
        active_socket[0] = conn.sock
        response = conn.getresponse()
        response_headers = {key.lower(): value for key, value in response.getheaders()}
        raw = bytearray()
        while True:
            if time.monotonic() >= deadline:
                expired.set()
                raise TimeoutError
            if cancelled.is_set():
                raise AtelierError("요청을 취소했어요.")
            chunk = response.read1(min(65_536, max_response + 1 - len(raw)))
            if not chunk:
                break
            raw.extend(chunk)
            if len(raw) > max_response:
                raise AtelierError("외부 AI 응답이 너무 커서 안전하게 표시할 수 없어요.")
        if expired.is_set():
            raise TimeoutError
        if cancelled.is_set():
            raise AtelierError("요청을 취소했어요.")
        return HttpResponse(response.status, response_headers, bytes(raw))
    except AtelierError:
        raise
    except (TimeoutError, socket.timeout) as exc:
        if _is_cancelled(cancel, cancelled):
            raise AtelierError("요청을 취소했어요.") from exc
        if request_sent or conn.sock is not None:
            raise AtelierTimeoutError(
                "무료 AI 응답이 오래 걸려요. 잠시 후 다시 시도해 주세요.") from exc
        raise AtelierConnectionError(
            "무료 AI 응답이 오래 걸려요. 잠시 후 다시 시도해 주세요.") from exc
    except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
        if _is_cancelled(cancel, cancelled):
            raise AtelierError("요청을 취소했어요.") from exc
        if expired.is_set():
            if request_sent or conn.sock is not None:
                raise AtelierTimeoutError(
                    "무료 AI 응답이 오래 걸려요. 잠시 후 다시 시도해 주세요.") from exc
            raise AtelierConnectionError(
                "무료 AI 응답이 오래 걸려요. 잠시 후 다시 시도해 주세요.") from exc
        if request_sent or conn.sock is not None:
            raise AtelierError(
                "외부 AI 응답을 받지 못했어요. 잠시 후 다시 시도해 주세요.") from exc
        raise AtelierConnectionError(
            "외부 AI에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.") from exc
    finally:
        stop.set()
        timer.cancel()
        if response is not None:
            response.close()
        conn.close()
