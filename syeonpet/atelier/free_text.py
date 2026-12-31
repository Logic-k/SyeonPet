"""Keyless external free text services for image-prompt translation.

Only fixed public endpoints are called. A failure falls through to the next
listed free service for this explicitly requested prompt-refinement action.
The UI discloses that retry behaviour before the button is used.
"""
from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable

from .models import AtelierError, MAX_PROMPT_CHARS, MAX_RESPONSE_BYTES, RefineResult
from .transport import (AtelierConnectionError, AtelierTimeoutError, Transport,
                        post_json)

PROVIDERS: dict[str, tuple[str, str]] = {
    # Keep these as fixed literals. User-controlled URLs never belong here.
    "vireonix": ("https://vireonix.ai/v1/chat/completions", "auto"),
    "jarvisclaw": ("https://api.jarvisclaw.ai/v1/chat/completions", "auto/free"),
    "kilo": ("https://api.kilo.ai/api/gateway/chat/completions", "kilo-auto/free"),
    "ovhcloud": ("https://oai.endpoints.kepler.ai.cloud.ovh.net/v1/chat/completions", "gpt-oss-120b"),
}
DEFAULT_ORDER = ("vireonix", "jarvisclaw", "kilo", "ovhcloud")
PROVIDER_LABELS = {
    "vireonix": "Vireonix", "jarvisclaw": "JarvisClaw", "kilo": "Kilo", "ovhcloud": "OVHcloud",
}
_SPACING = {"ovhcloud": 30.0}
# DNS/connect/TLS failure means this PC could not reach the provider at all.
# Stop the whole fallback chain instead of repeating the same local failure.
# A response timeout is different: the provider was reachable, so try the next.
CONNECTION_UNAVAILABLE_MESSAGE = (
    "무료 프롬프트 도우미에 연결하지 못했어요. 인터넷 연결을 확인해 주세요."
)
# Shared per-process pacing mirrors the keyless tiers' own limits. Locks are
# never exposed; another app on the same IP still shares the provider limit.
_locks = {name: threading.Lock() for name in PROVIDERS}
_last_started: dict[str, float] = {}


def _decode_chat(body: bytes, *, timeout_message: str = "무료 AI 응답이 오래 걸려요. 잠시 후 다시 시도해 주세요.") -> str:
    try:
        value = json.loads(body.decode("utf-8"))
        choice = value["choices"][0]
        finish = choice.get("finish_reason")
        if finish in ("length", "max_tokens"):
            raise AtelierError("무료 AI 응답이 중간에 잘렸어요. 원문을 조금 줄여 보세요.")
        if finish == "content_filter":
            raise AtelierError("무료 AI가 이 내용을 다듬지 못했어요. 원문 그대로 만들어 보세요.")
        if finish is not None and finish != "stop":
            raise AtelierError("무료 AI 응답을 읽지 못했어요.")
        result = choice["message"]["content"]
        if not isinstance(result, str) or not result.strip():
            raise AtelierError("무료 AI가 빈 응답을 보냈어요.")
        return result.strip()
    except AtelierError:
        raise
    except (KeyError, IndexError, AttributeError, TypeError, ValueError, UnicodeError) as exc:
        raise AtelierError("무료 AI 응답을 읽지 못했어요.") from exc


class KeylessPromptClient:
    """Try the configured keyless text services in order; no local fallback model."""

    def __init__(self, order: tuple[str, ...] = DEFAULT_ORDER,
                 transport: Transport = post_json, *, timeout: float = 55.0):
        unknown = [name for name in order if name not in PROVIDERS]
        if unknown or not order:
            raise ValueError("unknown keyless provider order")
        self.order = tuple(order)
        self.transport = transport
        self.timeout = max(1.0, min(float(timeout), 90.0))

    def refine(self, instructions: str, payload: dict, *,
               cancel: threading.Event | None = None,
               accept: Callable[[str, str, str], RefineResult | None] | None = None) -> RefineResult:
        """Return the first reply accepted by *accept* or a direct decoded reply.

        With an accept callback, a provider's reply that breaks the optimizer
        contract (false UNCHANGED on a Korean/vague draft, literal marker,
        over-length output) is a provider-specific miss: release its lock and
        try the next provider. Exhausting the chain after such a miss is an
        error, never a successful "unchanged" result.
        """
        if not isinstance(instructions, str) or not instructions.strip() or not isinstance(payload, dict):
            raise AtelierError("프롬프트 다듬기 요청이 올바르지 않아요.")
        last_error: str | None = None
        contract_missed = False
        for name in self.order:
            if cancel is not None and cancel.is_set():
                raise AtelierError("요청을 취소했어요.")
            url, model = PROVIDERS[name]
            acquired = False
            try:
                lock = _locks[name]
                if not lock.acquire(blocking=False):
                    last_error = "another request is already running"
                    continue
                acquired = True
                spacing = _SPACING.get(name, 0.0)
                now = time.monotonic()
                previous = _last_started.get(name)
                if spacing and previous is not None and now - previous < spacing:
                    last_error = "free tier cooldown"
                    continue
                _last_started[name] = now
                request_body = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": instructions},
                        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                    ],
                    "stream": False,
                }
                response = self.transport(url, request_body, headers=None, timeout=self.timeout,
                                          cancel=cancel, max_response=MAX_RESPONSE_BYTES)
                if response.status != 200:
                    if response.status == 429:
                        last_error = "free tier limit reached"
                    elif response.status in (402, 401, 403):
                        last_error = "free tier unavailable"
                    elif response.status >= 500:
                        last_error = "temporary service failure"
                    else:
                        last_error = "request rejected"
                    continue
                text = _decode_chat(response.body)
                if cancel is not None and cancel.is_set():
                    raise AtelierError("요청을 취소했어요.")
                # Services may answer with {"prompt": "..."} rather than plain text.
                if name == "vireonix":
                    fenced = re.fullmatch(r"```(?:json)?[\t ]*\n([\s\S]*?)\n```[\t ]*", text, re.I)
                    candidate = fenced.group(1).strip() if fenced else text.strip()
                    if re.fullmatch(r'\{\s*"prompt"\s*:\s*"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"\s*\}', candidate):
                        try:
                            inner = json.loads(candidate)["prompt"]
                            if isinstance(inner, str) and inner.strip():
                                text = inner.strip()
                        except (ValueError, KeyError):
                            pass
                if accept is None:
                    return RefineResult(text=text, provider=name, model=model)
                if cancel is not None and cancel.is_set():
                    raise AtelierError("요청을 취소했어요.")
                try:
                    accepted = accept(text, name, model)
                except AtelierError as exc:
                    if cancel is not None and cancel.is_set():
                        raise AtelierError("요청을 취소했어요.") from exc
                    if "취소" in str(exc) or "다듬지 못했어요" in str(exc):
                        raise
                    contract_missed = True
                    last_error = str(exc)
                    continue
                if accepted is not None:
                    return accepted
                contract_missed = True
                last_error = "optimizer reply did not satisfy the contract"
                continue
            except AtelierTimeoutError as exc:
                if cancel is not None and cancel.is_set():
                    raise AtelierError("요청을 취소했어요.") from exc
                last_error = str(exc)
                continue
            except AtelierConnectionError as exc:
                if cancel is not None and cancel.is_set():
                    raise AtelierError("요청을 취소했어요.") from exc
                # DNS/TCP/TLS failure is local-network-wide, not
                # provider-specific: do not call the remaining services.
                raise AtelierConnectionError(CONNECTION_UNAVAILABLE_MESSAGE) from exc
            except AtelierError as exc:
                if cancel is not None and cancel.is_set():
                    raise AtelierError("요청을 취소했어요.") from exc
                if "취소" in str(exc):
                    raise
                # A provider's content filter is not a transport failure:
                # never retry the same rejected prompt at another provider.
                if "다듬지 못했어요" in str(exc):
                    raise
                last_error = str(exc)
            finally:
                if acquired:
                    lock.release()
        if contract_missed:
            raise AtelierError("무료 프롬프트 도우미가 장면을 다듬지 않고 원문만 돌려보냈어요.")
        raise AtelierError(
            "무료 프롬프트 도우미가 지금 응답하지 않아요. 잠시 후 다시 시도하거나 "
            "원문 그대로 한 장을 만들어 보세요.")
