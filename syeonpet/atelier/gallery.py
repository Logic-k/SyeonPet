"""Local-only gallery for generated images and their minimal provenance."""
from __future__ import annotations

import json
import math
import os
import re
import secrets
import stat
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .models import AtelierError, MAX_PROMPT_CHARS
from .prompts import STYLES

_ID_RE = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{8}")
_IMAGE_FILE_RE = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{8}\.(?:jpg|png|webp)")
_RECORD_FILE_RE = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{8}\.json")
_PROVIDER_RE = re.compile(r"[a-z0-9-]{1,32}")
_MODEL_RE = re.compile(r"[A-Za-z0-9._/@-]{0,96}")
_STYLE_IDS = {style.id for style in STYLES}


@dataclass(frozen=True)
class GalleryItem:
    id: str
    filename: str
    prompt: str
    style_id: str
    provider: str
    model: str
    created_at: float


@dataclass(frozen=True)
class ClearResult:
    """What ``Gallery.clear`` or ``Gallery.delete`` actually removed, and what it could not."""

    images_removed: int = 0
    records_removed: int = 0
    failures: int = 0


def default_root() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise AtelierError("이 PC의 사용자 저장 폴더를 찾지 못했어요.")
    return Path(local) / "SyeonPet" / "Atelier"


def _atomic_write(path: Path, data: bytes) -> None:
    fd, temporary = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = ""
    finally:
        if temporary:
            try:
                Path(temporary).unlink(missing_ok=True)
            except OSError:
                pass


def _extension(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    raise AtelierError("저장할 수 있는 이미지 형식이 아니에요.")


class Gallery:
    """Each image and its small JSON record are written atomically."""

    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root is not None else default_root()
        self.images_dir = self.root / "images"
        self.items_dir = self.root / "items"

    def _ensure(self) -> None:
        self.images_dir.mkdir(parents=True, exist_ok=True)
        self.items_dir.mkdir(parents=True, exist_ok=True)

    def save(self, data: bytes, *, prompt: str, style_id: str,
             provider: str = "cloudflare", model: str = "", created_at: float | None = None) -> GalleryItem:
        if not isinstance(data, bytes) or not 16 <= len(data) <= 8 * 1024 * 1024:
            raise AtelierError("저장할 이미지가 올바르지 않아요.")
        ext = _extension(data)
        if not isinstance(prompt, str):
            raise AtelierError("이미지 기록이 올바르지 않아요.")
        prompt = prompt.strip()
        if not prompt or len(prompt) > MAX_PROMPT_CHARS:
            raise AtelierError("이미지 기록이 올바르지 않아요.")
        if style_id not in _STYLE_IDS:
            raise AtelierError("이미지 스타일 기록이 올바르지 않아요.")
        clean_provider = re.sub(r"[^a-z0-9-]", "", str(provider).lower())[:32] or "external"
        clean_model = re.sub(r"[^A-Za-z0-9._/@-]", "", str(model))[:96]
        stamp = time.time() if created_at is None else float(created_at)
        if not (stamp > 0 and stamp < 10_000_000_000):
            raise AtelierError("이미지 기록 시간이 올바르지 않아요.")
        self._ensure()
        item_id = time.strftime("%Y%m%d-%H%M%S", time.gmtime(stamp)) + "-" + secrets.token_hex(4)
        filename = item_id + "." + ext
        item = GalleryItem(item_id, filename, prompt, style_id, clean_provider, clean_model, stamp)
        image_path = self.images_dir / filename
        record_path = self.items_dir / (item_id + ".json")
        _atomic_write(image_path, data)
        try:
            _atomic_write(record_path, (json.dumps(asdict(item), ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        except BaseException:
            image_path.unlink(missing_ok=True)
            raise
        return item

    def image_path(self, item: GalleryItem) -> Path:
        if not isinstance(item, GalleryItem) or not _ID_RE.fullmatch(item.id) or Path(item.filename).name != item.filename:
            raise AtelierError("이미지 위치가 올바르지 않아요.")
        return self.images_dir / item.filename

    def _parse_record(self, record: Path) -> GalleryItem | None:
        """Parse one generated record without requiring its image to still exist.

        Returns ``None`` unless the fields are valid, the id matches the record
        stem, and the filename is exactly the generated id plus jpg/png/webp.
        Callers decide whether the image must currently be present (listing) or
        may already be gone (record cleanup after an image was removed).
        """
        try:
            data = json.loads(record.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return None
            raw_id = data["id"]
            raw_filename = data["filename"]
            raw_prompt = data["prompt"]
            raw_style = data["style_id"]
            raw_provider = data["provider"]
            raw_model = data["model"]
            raw_stamp = data["created_at"]
            if not all(isinstance(value, str) for value in (
                    raw_id, raw_filename, raw_prompt, raw_style, raw_provider, raw_model)):
                return None
            # JSON booleans are ints in Python; a timestamp must be an actual
            # JSON number, finite, and within the same range Gallery.save writes.
            if type(raw_stamp) not in (int, float):
                return None
            item = GalleryItem(
                id=raw_id, filename=raw_filename, prompt=raw_prompt,
                style_id=raw_style, provider=raw_provider,
                model=raw_model, created_at=float(raw_stamp),
            )
            if (not _ID_RE.fullmatch(item.id) or record.stem != item.id
                    or item.filename not in (item.id + ".jpg", item.id + ".png", item.id + ".webp")
                    or item.style_id not in _STYLE_IDS or not item.prompt.strip()
                    or len(item.prompt) > MAX_PROMPT_CHARS
                    or not _PROVIDER_RE.fullmatch(item.provider)
                    or not _MODEL_RE.fullmatch(item.model)
                    or not math.isfinite(item.created_at)
                    or not (0 < item.created_at < 10_000_000_000)):
                return None
            return item
        except (OSError, ValueError, KeyError, TypeError, OverflowError, AtelierError):
            return None

    def _scan_all(self) -> list[GalleryItem]:
        """Read every valid record that still has its regular image, newest first."""
        if self.root.is_symlink() or self.images_dir.is_symlink() or self.items_dir.is_symlink():
            return []
        if not self.items_dir.is_dir():
            return []
        found: list[GalleryItem] = []
        for record in self.items_dir.glob("*.json"):
            if record.is_symlink() or not record.is_file():
                continue
            item = self._parse_record(record)
            if item is None:
                continue
            image = self.image_path(item)
            if image.is_symlink() or not image.is_file():
                continue
            found.append(item)
        found.sort(key=lambda item: (item.created_at, item.id), reverse=True)
        return found

    def items(self, limit: int = 60) -> list[GalleryItem]:
        return self._scan_all()[:max(0, int(limit))]

    def summary(self, preview_limit: int = 24) -> tuple[list[GalleryItem], int]:
        """Return the newest preview items plus the true count of all valid items."""
        found = self._scan_all()
        return found[:max(0, int(preview_limit))], len(found)

    @staticmethod
    def _clear_generated(directory: Path, pattern: re.Pattern[str]) -> tuple[int, int]:
        """Delete generated-name regular files directly in *directory*.

        Returns ``(removed, failures)``. Symlinks and directories are skipped,
        and a symlinked gallery directory is never followed.
        """
        if directory.is_symlink():
            return 0, 1
        if not directory.is_dir():
            return 0, 0
        removed = failures = 0
        try:
            entries = list(os.scandir(directory))
        except FileNotFoundError:
            return 0, 0
        except OSError:
            return 0, 1
        for entry in entries:
            if not pattern.fullmatch(entry.name):
                continue
            try:
                if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                    continue
                os.unlink(entry.path)
                removed += 1
            except FileNotFoundError:
                continue
            except OSError:
                failures += 1
        return removed, failures

    def clear(self) -> ClearResult:
        """Remove only generated-name gallery files, with a truthful per-entry tally."""
        if self.root.is_symlink():
            return ClearResult(failures=1)
        images, image_failures = self._clear_generated(self.images_dir, _IMAGE_FILE_RE)
        records, record_failures = self._clear_generated(self.items_dir, _RECORD_FILE_RE)
        return ClearResult(images_removed=images, records_removed=records,
                           failures=image_failures + record_failures)

    def delete(self, item_id: str) -> ClearResult:
        """Remove one exact generated image/record pair, truthfully tallied.

        The image is unlinked first. Any failure other than the image already
        being gone keeps the valid record untouched so the item stays visible
        and retryable. Once the image is absent, an exact record left behind
        (an orphan) can be cleaned up by calling delete again with the same id.
        """
        if not isinstance(item_id, str) or not _ID_RE.fullmatch(item_id):
            return ClearResult(failures=1)
        if self.root.is_symlink() or self.images_dir.is_symlink() or self.items_dir.is_symlink():
            return ClearResult(failures=1)
        record = self.items_dir / (item_id + ".json")
        try:
            record_mode = record.lstat().st_mode
        except FileNotFoundError:
            return ClearResult()
        except OSError:
            return ClearResult(failures=1)
        if stat.S_ISLNK(record_mode) or not stat.S_ISREG(record_mode):
            return ClearResult(failures=1)
        item = self._parse_record(record)
        if item is None or item.id != item_id:
            return ClearResult(failures=1)
        image = self.images_dir / item.filename
        try:
            image_mode = image.lstat().st_mode
        except FileNotFoundError:
            image_mode = None  # unlink below reports the already-gone image
        except OSError:
            return ClearResult(failures=1)
        if image_mode is not None and (stat.S_ISLNK(image_mode) or not stat.S_ISREG(image_mode)):
            # A symlink or directory at the generated image path is never ours
            # to follow or remove.
            return ClearResult(failures=1)
        try:
            image.unlink()
            images_removed = 1
        except FileNotFoundError:
            images_removed = 0
        except OSError:
            # The valid record stays so the image remains listed and retryable.
            return ClearResult(failures=1)
        try:
            record.unlink()
            records_removed = 1
        except FileNotFoundError:
            records_removed = 0
        except OSError:
            return ClearResult(images_removed=images_removed, records_removed=0, failures=1)
        return ClearResult(images_removed=images_removed, records_removed=records_removed, failures=0)
