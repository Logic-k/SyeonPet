"""Quiet Atelier: free external AI image generation for Syeon.

No local model or on-device inference lives here. Image prompts are sent only
when the user explicitly asks for them, and results are stored locally.
"""
from __future__ import annotations

__all__ = ["models", "prompts", "gallery", "cloudflare", "pollinations", "free_text",
           "transport", "credentials"]
