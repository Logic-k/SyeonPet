"""Qt worker threads. Network work never runs on the UI thread."""
from __future__ import annotations

import threading

from PySide6.QtCore import QThread, Signal

from .models import AtelierError


class RefineWorker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, idea: str, style_id: str, parent=None):
        super().__init__(parent)
        self.idea = idea
        self.style_id = style_id
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def run(self):
        from .prompts import refine_image_prompt
        try:
            result = refine_image_prompt(self.idea, self.style_id, cancel=self._cancel)
        except AtelierError as exc:
            if self._cancel.is_set() or "취소" in str(exc):
                self.cancelled.emit()
            else:
                self.failed.emit(str(exc))
        except Exception:
            if self._cancel.is_set():
                self.cancelled.emit()
            else:
                self.failed.emit("무료 AI로 프롬프트를 다듬지 못했어요. 원문 그대로 만들어 보세요.")
        else:
            if self._cancel.is_set():
                self.cancelled.emit()
            else:
                self.succeeded.emit(result)


class GenerateWorker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, prompt: str, parent=None, *, provider: str = "pollinations",
                 account_id: str = "", api_token: str = ""):
        super().__init__(parent)
        if provider not in ("pollinations", "pollinations-classic", "cloudflare"):
            raise ValueError("unknown Atelier image provider")
        self.prompt = prompt
        self.provider = provider
        self._account_id = account_id if provider == "cloudflare" else ""
        self._api_token = api_token
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def run(self):
        try:
            if self.provider == "cloudflare":
                from .cloudflare import CloudflareImageClient
                client = CloudflareImageClient(self._account_id, self._api_token)
                image = client.generate(self.prompt, cancel=self._cancel)
            else:
                from .pollinations import PollinationsClassicClient
                image = PollinationsClassicClient().generate(self.prompt, cancel=self._cancel)
        except AtelierError as exc:
            if self._cancel.is_set() or "취소" in str(exc):
                self.cancelled.emit()
            else:
                self.failed.emit(str(exc))
        except Exception:
            if self._cancel.is_set():
                self.cancelled.emit()
            else:
                self.failed.emit("무료 이미지를 만들지 못했어요. 프롬프트는 그대로 두었으니 잠시 후 다시 시도해 주세요.")
        else:
            if self._cancel.is_set():
                self.cancelled.emit()
            else:
                self.succeeded.emit(image)
