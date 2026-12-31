"""Shared, presentation-free types and limits for the Atelier."""
from __future__ import annotations

from dataclasses import dataclass

MAX_IDEA_CHARS = 600
MAX_PROMPT_CHARS = 2048
DEFAULT_STEPS = 4
MAX_STEPS = 8
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_RESPONSE_BYTES = 12 * 1024 * 1024
IMAGE_MODEL = "@cf/black-forest-labs/flux-1-schnell"
IMAGE_MODEL_LABEL = "FLUX.1 schnell"
CLOUDFLARE_FREE_NEURONS = 10_000


class AtelierError(ValueError):
    """A safe, user-facing failure. Never carries credentials or raw replies."""


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes


@dataclass(frozen=True)
class RefineResult:
    text: str
    provider: str
    model: str
    # False when the optimizer deliberately kept the draft as written
    # (UNCHANGED sentinel or an exact echo). The window then leaves the editor,
    # its refined state and its revert anchor untouched.
    changed: bool = True
    # rewritten | unchanged | declined_injection | declined_credential
    reason: str = "rewritten"


@dataclass(frozen=True)
class GeneratedImage:
    data: bytes
    media_type: str
    provider: str = "cloudflare"
    model: str = IMAGE_MODEL
    steps: int | None = DEFAULT_STEPS
