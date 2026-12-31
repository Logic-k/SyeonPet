"""Account-free Pollinations Classic image generation.

Official Classic API contract (verified live on 2026-12-24):
  * free, no signup, no key, best effort, rate-limited per IP;
  * one anonymous model, JPEG output with a small Pollinations logo;
  * one image at a time and at least 45 seconds between images;
  * over the limit returns HTTP 402 with Retry-After.

The prompt travels in the URL path, as the documented API requires. Therefore
the caller must show a clear no-sensitive-content warning before the first use.

The process-wide local wait is reason-aware:
  * a validated image keeps the full 45 s interval measured from request start;
    this is the provider-politeness transport gate only. The Accountless UI
    deliberately adds its own visible completion-anchored 45 s pause on a
    successful Classic image and waits for the later gate (see
    atelier_ui._cooldown_remaining and _generation_succeeded);
  * HTTP 402/429 use the server's authoritative Retry-After;
  * prompt/model rejections (400/413/422) never lock retries;
  * other definitive failures and invalid image bodies get a short local pause
    (FAILURE_RETRY_SECONDS) measured from the failure moment;
  * ambiguous transport failures keep the conservative full window measured
    from the original request start.
"""
from __future__ import annotations

import math
import re
import secrets
import threading
import time
from typing import Callable
from urllib.parse import quote, urlencode

from PySide6.QtGui import QImage

from version import APP_VERSION

from .models import AtelierError, GeneratedImage, MAX_IMAGE_BYTES, MAX_PROMPT_CHARS
from .transport import get_bytes

PROVIDER = "pollinations-classic"
BASE_URL = "https://image.pollinations.ai/prompt/"
COOLDOWN_SECONDS = 45.0
FAILURE_RETRY_SECONDS = 5.0
DEFAULT_WIDTH = 768
DEFAULT_HEIGHT = 768
_MAX_RESPONSE = MAX_IMAGE_BYTES + 256 * 1024
_USER_AGENT = f"SyeonPet-Atelier/{APP_VERSION} (Windows desktop pet; official Classic API)"

# Local wait reasons. "attempt", "interval" and "ambiguous" are anchored to
# the original request start; "rate_limit" and "retry" to the response moment.
# Only "retry" and "ambiguous" are failure-origin waits.
_FAILURE_WAIT_REASONS = ("retry", "ambiguous")

_lock = threading.Lock()
_last_started: float | None = None
_cooldown_until: float | None = None
_cooldown_reason: str | None = None
_attempt_serial = 0
_active_owner: int | None = None
_clock = time.monotonic


def cooldown_remaining() -> int:
    """Whole seconds until this process may make another free Classic image."""
    with _lock:
        until = _cooldown_until
        if until is None:
            return 0
        remaining = until - _clock()
    return max(0, math.ceil(remaining)) if remaining > 0 else 0


def failure_retry_remaining() -> int:
    """Whole seconds left on a failure-origin retry pause.

    Success intervals, in-flight attempts and authoritative server rate limits
    return 0 because their wait is explained as a free-image/server interval,
    not as a local retry backoff.
    """
    with _lock:
        if _cooldown_until is None or _cooldown_reason not in _FAILURE_WAIT_REASONS:
            return 0
        remaining = _cooldown_until - _clock()
    return max(0, math.ceil(remaining)) if remaining > 0 else 0


def cooldown_reason() -> str | None:
    """Read-only view of the last recorded wait reason (diagnostics/tests)."""
    with _lock:
        return _cooldown_reason


def reset_cooldown_for_tests() -> None:
    global _last_started, _cooldown_until, _cooldown_reason, _active_owner
    with _lock:
        _last_started = None
        _cooldown_until = None
        _cooldown_reason = None
        _active_owner = None


def _pending_message(reason: str | None) -> str:
    """Timeless refusal text for an overlapping enforced request.

    Only the controls show live remaining seconds; the explanation names the
    reason and the rule, never the outcome-specific time left on this request.
    """
    if reason in _FAILURE_WAIT_REASONS:
        return ("직전 무료 요청이 이미지를 만들지 못했거나 아직 끝나지 않았어요. "
                "버튼에 남은 시간이 표시되는 동안은 다시 시도할 수 없고, "
                "그 시간이 지나면 다시 시도할 수 있어요.")
    if reason == "rate_limit":
        return ("무료 이미지 차례가 아니어서 서버가 잠시 기다리라고 알려 왔어요. "
                "대기 중에는 남은 시간이 버튼에 표시돼요.")
    if reason == "attempt":
        return ("무료 이미지는 한 번에 한 장만 만들 수 있어요. "
                "먼저 보낸 요청의 차례가 끝나면 다시 시도할 수 있어요. "
                "대기 중에는 남은 시간이 버튼에 표시돼요.")
    return ("무료 이미지는 같은 인터넷 연결에서 45초에 한 장이에요. "
            "대기 중에는 남은 시간이 버튼에 표시돼요.")


def _start_attempt() -> tuple[int, float]:
    """Atomically refuse an overlapping request or claim the next window."""
    global _last_started, _cooldown_until, _cooldown_reason, _attempt_serial, _active_owner
    with _lock:
        now = _clock()
        if _cooldown_until is not None:
            remaining = _cooldown_until - now
            if remaining > 0:
                raise AtelierError(_pending_message(_cooldown_reason))
        _attempt_serial += 1
        _active_owner = _attempt_serial
        _last_started = now
        _cooldown_until = now + COOLDOWN_SECONDS
        _cooldown_reason = "attempt"
        return _active_owner, now


def _mark_interval(owner: int, started: float | None) -> None:
    """A valid image was produced (or cancelled after one): keep the full interval.

    The deadline remains anchored to the original request start. This is the
    core provider-politeness transport gate only; the Accountless UI adds its
    own completion-anchored 45 s visible pause and enforces the later gate.
    """
    global _cooldown_until, _cooldown_reason, _active_owner
    with _lock:
        if _active_owner != owner:
            return
        if started is None:
            started = _last_started if _last_started is not None else _clock()
        _cooldown_until = started + COOLDOWN_SECONDS
        _cooldown_reason = "interval"
        _active_owner = None


def _mark_rate_limit(owner: int, retry: float) -> None:
    """Server is authoritative when another app or device on the same connection used the slot."""
    global _cooldown_until, _cooldown_reason, _active_owner
    with _lock:
        if _active_owner != owner:
            return
        _cooldown_until = _clock() + retry
        _cooldown_reason = "rate_limit"
        _active_owner = None


def _mark_rejected(owner: int) -> None:
    """Prompt/model rejection: no image was made, so the user may edit and retry at once."""
    global _last_started, _cooldown_until, _cooldown_reason, _active_owner
    with _lock:
        if _active_owner != owner:
            return
        _last_started = None
        _cooldown_until = None
        _cooldown_reason = None
        _active_owner = None


def _mark_definitive_failure(owner: int) -> None:
    """Definitive error response/invalid body: brief local backoff from this failure moment."""
    global _cooldown_until, _cooldown_reason, _active_owner
    with _lock:
        if _active_owner != owner:
            return
        _cooldown_until = _clock() + FAILURE_RETRY_SECONDS
        _cooldown_reason = "retry"
        _active_owner = None


def _mark_ambiguous(owner: int) -> None:
    """Transport exception: the server may still finish an image, so keep the start-anchored window."""
    global _cooldown_reason, _active_owner
    with _lock:
        if _active_owner != owner:
            return
        _cooldown_reason = "ambiguous"
        _active_owner = None


def _retry_after(value: object) -> int:
    text = str(value or "").strip()
    if re.fullmatch(r"[0-9]{1,5}", text):
        return max(0, min(int(text), 3600))
    return int(COOLDOWN_SECONDS)


def _media_type(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _decodable_image(data: bytes) -> bool:
    """Reject magic-prefixed garbage/truncated payloads before calling them an image.

    QImage decoding is reentrant and runs in the generation worker's QThread;
    the UI later reuses the still-valid complete JPEG. A magic-byte check alone
    would misclassify a truncated body as success and wrongly start the 45 s
    next-image interval instead of the short definitive-failure retry pause.
    """
    if not data:
        return False
    image = QImage.fromData(data)
    return not image.isNull() and image.width() > 0 and image.height() > 0


def _model_used(headers: dict[str, str]) -> str:
    value = str(headers.get("x-model-used") or "").strip()
    if re.fullmatch(r"[A-Za-z0-9._/@:-]{1,80}", value):
        return value
    return "classic"


class PollinationsClassicClient:
    """One anonymous official Classic GET, with local + server cooldown handling."""

    def __init__(self, *, transport: Callable = get_bytes, timeout: float = 85.0,
                 enforce_cooldown: bool = True, width: int = DEFAULT_WIDTH,
                 height: int = DEFAULT_HEIGHT):
        self.transport = transport
        self.timeout = max(10.0, min(float(timeout), 150.0))
        self.enforce_cooldown = bool(enforce_cooldown)
        if type(width) is not int or type(height) is not int or not (
                64 <= width <= 768 and 64 <= height <= 768):
            raise ValueError("Pollinations Classic width/height must be integers in 64..768")
        self.width = width
        self.height = height

    def generate(self, prompt: str, *, seed: int | None = None,
                 cancel: threading.Event | None = None) -> GeneratedImage:
        if not isinstance(prompt, str):
            raise AtelierError("이미지 프롬프트가 비어 있어요.")
        prompt = re.sub(r"\s+", " ", prompt).strip()
        if not prompt:
            raise AtelierError("만들고 싶은 장면을 적어 주세요.")
        if len(prompt) > MAX_PROMPT_CHARS:
            raise AtelierError(f"이미지 프롬프트는 {MAX_PROMPT_CHARS}자 이내여야 해요.")
        if seed is None:
            seed = secrets.randbelow(2_147_483_646) + 1
        if type(seed) is not int or not 1 <= seed <= 2_147_483_647:
            raise AtelierError("이미지 시드 값이 올바르지 않아요.")
        if cancel is not None and cancel.is_set():
            raise AtelierError("요청을 취소했어요.")
        # Pre-send validation/cancel errors happen before any cooldown starts.
        owner: int | None = None
        started = 0.0
        if self.enforce_cooldown:
            owner, started = _start_attempt()
        query = urlencode({"width": self.width, "height": self.height,
                           "seed": seed, "safe": "true"})
        url = BASE_URL + quote(prompt, safe="") + "?" + query
        try:
            response = self.transport(
                url, headers={"User-Agent": _USER_AGENT, "Accept": "image/jpeg"},
                timeout=self.timeout, cancel=cancel, max_response=_MAX_RESPONSE,
            )
        except BaseException:
            # Timeout/connection/cancel before a complete response: ambiguous.
            # The server may still finish an image, so keep the full window from
            # the original request start and only flag it as failure-origin.
            if self.enforce_cooldown:
                _mark_ambiguous(owner)
            raise
        if response.status in (402, 429):
            retry = _retry_after(response.headers.get("retry-after"))
            if self.enforce_cooldown:
                _mark_rate_limit(owner, retry)
            raise AtelierError(
                "지금은 무료 이미지 차례가 아니어서 서버가 잠시 기다리라고 알려 왔어요. "
                "서버가 알려 준 시간이 남아 있는 동안은 다시 시도할 수 없고, "
                "그 시간이 지나면 다시 시도할 수 있어요. "
                "대기 중에는 남은 시간이 ‘다시 시도’ 버튼에 표시돼요. "
                "같은 인터넷 연결에서는 45초에 한 장을 무료로 만들 수 있어요.")
        if response.status != 200:
            if response.status in (400, 413, 422):
                # No image was made and the prompt/model can be fixed: never lock retries.
                if self.enforce_cooldown:
                    _mark_rejected(owner)
                raise AtelierError("프롬프트가 무료 이미지 모델에 맞지 않거나 필터에 걸렸어요. 문장을 바꿔 다시 시도해 주세요.")
            if self.enforce_cooldown:
                _mark_definitive_failure(owner)
            if response.status >= 500:
                raise AtelierError("Pollinations 무료 이미지 서버가 잠시 바쁜가 봐요. 잠시 후 다시 시도해 주세요.")
            raise AtelierError("계정 없는 무료 이미지를 만들지 못했어요. 잠시 후 다시 시도해 주세요.")
        data = response.body
        media_type = _media_type(data)
        if (not data or len(data) > MAX_IMAGE_BYTES or media_type is None
                or not _decodable_image(data)):
            # A definitive HTTP 200 that is not a fully decodable image (HTML,
            # empty, oversize, magic-prefixed garbage or a truncated body):
            # brief local backoff instead of claiming an image was produced.
            if self.enforce_cooldown:
                _mark_definitive_failure(owner)
            raise AtelierError("무료 이미지 응답이 올바른 사진 파일이 아니에요. 잠시 후 다시 시도해 주세요.")
        if cancel is not None and cancel.is_set():
            # The full valid image arrived, so the server produced a picture:
            # this stays a success-origin interval, not a failure-origin wait.
            if self.enforce_cooldown:
                _mark_interval(owner, started)
            raise AtelierError("요청을 취소했어요.")
        if self.enforce_cooldown:
            _mark_interval(owner, started)
        return GeneratedImage(data=data, media_type=media_type, provider=PROVIDER,
                              model=_model_used(response.headers), steps=None)
