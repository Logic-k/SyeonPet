"""바탕화면 정리 — 규칙, 미리보기 계획, 이동과 되돌리기.

Pure Python: no Qt, no UI, no windows. Every path is passed in, so tests can
use a temporary folder and the app can point at the real desktop. The rules
are conservative by default: shortcuts, folders, hidden/system files and files
made a moment ago are never moved.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import stat as stat_module
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable

DEFAULT_FOLDER_NAME = "션 정리함"
JOURNAL_DIR_NAME = "_정리기록"
JOURNAL_SCHEMA = 1
#: Kept on the desktop: they are how the user launches things.
SHORTCUT_SUFFIXES = (".lnk", ".url", ".website", ".appref-ms")
#: Files Windows itself drops there and the user never means to tidy.
BUILTIN_IGNORED_NAMES = frozenset({"desktop.ini", "thumbs.db", ".ds_store"})
#: Names Windows reserves for devices; no folder may use them.
_RESERVED_NAMES = frozenset({"con", "prn", "aux", "nul",
                             *(f"com{number}" for number in range(1, 10)),
                             *(f"lpt{number}" for number in range(1, 10))})
_FORBIDDEN_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MAX_DESTINATION_PATH = 246

#: Category folder names, in display order, with the extensions each takes.
CATEGORIES: dict[str, tuple[str, ...]] = {
    "사진": (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".heic", ".heif",
             ".tif", ".tiff", ".svg", ".psd", ".raw", ".cr2", ".nef"),
    "문서": (".doc", ".docx", ".hwp", ".hwpx", ".txt", ".md", ".rtf", ".odt",
             ".pages", ".tex", ".log"),
    "표": (".xls", ".xlsx", ".xlsm", ".csv", ".numbers", ".ods"),
    "발표": (".ppt", ".pptx", ".pptm", ".key", ".odp"),
    "PDF": (".pdf",),
    "압축": (".zip", ".7z", ".rar", ".alz", ".egg", ".tar", ".gz", ".bz2", ".xz"),
    "영상": (".mp4", ".mov", ".avi", ".mkv", ".wmv", ".webm", ".m4v", ".mpg"),
    "소리": (".mp3", ".wav", ".flac", ".m4a", ".ogg", ".wma", ".aac"),
    "설치": (".exe", ".msi", ".msix", ".appx", ".bat", ".cmd", ".apk", ".dmg"),
}
OTHER_CATEGORY = "기타"
_CATEGORY_BY_SUFFIX = {suffix: name for name, suffixes in CATEGORIES.items() for suffix in suffixes}
#: Sorting so "기타" comes last even though it is not in CATEGORIES.
CATEGORY_ORDER: tuple[str, ...] = (*CATEGORIES, OTHER_CATEGORY)


def category_for(name: str) -> str:
    return _CATEGORY_BY_SUFFIX.get(Path(name).suffix.casefold(), OTHER_CATEGORY)


def _strings(value) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        value = re.split(r"[\n,;]+", value)
    try:
        items = list(value)
    except TypeError:
        return ()
    result = []
    for item in items:
        text = str(item).strip()
        if text and text not in result:
            result.append(text)
    return tuple(result)


def _number(value, default: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return max(low, min(high, number))


def _integer(value, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _boolean(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().casefold()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
    if isinstance(value, int):
        return bool(value)
    return default


def safe_folder_name(value: object) -> str:
    """A single, valid Windows folder name (never a path)."""
    name = _FORBIDDEN_NAME_CHARS.sub("", str(value or "")).strip().strip(".")
    name = re.sub(r"\s+", " ", name)
    if (not name or name in (".", "..") or name.casefold() in BUILTIN_IGNORED_NAMES
            or name.split(".")[0].casefold() in _RESERVED_NAMES):
        return DEFAULT_FOLDER_NAME
    return name[:60]


@dataclass(frozen=True)
class TidyRules:
    """What may be moved, and when Syeon decides the desktop is messy."""

    folder_name: str = DEFAULT_FOLDER_NAME
    auto_enabled: bool = True
    clutter_threshold: int = 12
    auto_every_minutes: int = 60
    max_auto_files: int = 8
    auto_min_age_minutes: int = 20
    manual_min_age_minutes: int = 2
    keep_recent_days: float = 0.0
    keep_shortcuts: bool = True
    organize_by_kind: bool = True
    exclude_names: tuple[str, ...] = ()
    exclude_globs: tuple[str, ...] = ()
    exclude_extensions: tuple[str, ...] = ()

    def normalized(self) -> "TidyRules":
        extensions = []
        for item in _strings(self.exclude_extensions):
            text = item.casefold()
            if not text.startswith("."):
                text = "." + text
            if len(text) > 1 and text not in extensions:
                extensions.append(text)
        return TidyRules(
            folder_name=safe_folder_name(self.folder_name),
            auto_enabled=_boolean(self.auto_enabled, True),
            clutter_threshold=_integer(self.clutter_threshold, 12, 3, 100),
            auto_every_minutes=_integer(self.auto_every_minutes, 60, 10, 24 * 60),
            max_auto_files=_integer(self.max_auto_files, 8, 1, 50),
            auto_min_age_minutes=_integer(self.auto_min_age_minutes, 20, 0, 7 * 24 * 60),
            manual_min_age_minutes=_integer(self.manual_min_age_minutes, 2, 0, 7 * 24 * 60),
            keep_recent_days=round(_number(self.keep_recent_days, 0.0, 0.0, 365.0), 2),
            keep_shortcuts=_boolean(self.keep_shortcuts, True),
            organize_by_kind=_boolean(self.organize_by_kind, True),
            exclude_names=_strings(self.exclude_names),
            exclude_globs=_strings(self.exclude_globs),
            exclude_extensions=tuple(extensions),
        )

    def to_dict(self) -> dict:
        rules = self.normalized()
        return {
            "folder_name": rules.folder_name,
            "auto_enabled": rules.auto_enabled,
            "clutter_threshold": rules.clutter_threshold,
            "auto_every_minutes": rules.auto_every_minutes,
            "max_auto_files": rules.max_auto_files,
            "auto_min_age_minutes": rules.auto_min_age_minutes,
            "manual_min_age_minutes": rules.manual_min_age_minutes,
            "keep_recent_days": rules.keep_recent_days,
            "keep_shortcuts": rules.keep_shortcuts,
            "organize_by_kind": rules.organize_by_kind,
            "exclude_names": list(rules.exclude_names),
            "exclude_globs": list(rules.exclude_globs),
            "exclude_extensions": list(rules.exclude_extensions),
        }

    @classmethod
    def from_dict(cls, data: object) -> "TidyRules":
        if not isinstance(data, dict):
            return cls().normalized()
        fields = cls.__dataclass_fields__
        values = {key: data[key] for key in data if key in fields}
        return cls(**values).normalized()  # type: ignore[arg-type]


@dataclass(frozen=True)
class DesktopItem:
    path: Path
    size: int
    mtime: float
    is_dir: bool
    hidden: bool
    shortcut: bool

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def category(self) -> str:
        return category_for(self.name)


@dataclass(frozen=True)
class PlannedMove:
    source: Path
    destination: Path
    category: str

    @property
    def name(self) -> str:
        return self.source.name


@dataclass(frozen=True)
class SkippedItem:
    path: Path
    reason: str


@dataclass
class TidyPlan:
    desktop: Path
    tidy_root: Path
    rules: TidyRules
    moves: list[PlannedMove] = field(default_factory=list)
    skipped: list[SkippedItem] = field(default_factory=list)
    file_count: int = 0
    eligible: int = 0
    cluttered: bool = False
    auto: bool = False
    created_at: float = 0.0

    @property
    def move_count(self) -> int:
        return len(self.moves)

    def skip_reasons(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.skipped:
            counts[item.reason] = counts.get(item.reason, 0) + 1
        return counts

    def move_names(self) -> list[str]:
        return [move.name for move in self.moves]


def _is_within(path: Path, root: Path) -> bool:
    try:
        Path(os.path.normcase(str(path))).relative_to(Path(os.path.normcase(str(root))))
        return True
    except ValueError:
        return False


def desktop_directory() -> Path | None:
    """The user's real desktop, including OneDrive-redirected folders."""
    env = os.environ.get("SYEONPET_DESKTOP_DIR")
    if env and env.strip():
        candidate = Path(env.strip()).expanduser()
        return candidate if candidate.is_dir() else None
    path = _windows_desktop_directory() if os.name == "nt" else None
    if path is None:
        home = Path.home()
        candidates = [home / "Desktop", home / "바탕 화면", home / "OneDrive" / "Desktop",
                      home / "OneDrive" / "바탕 화면"]
        path = next((candidate for candidate in candidates if candidate.is_dir()), None)
    return path


def _windows_desktop_directory() -> Path | None:
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                        ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

        folder_id = GUID(0xB4BFCC3A, 0xDB2C, 0x424C,
                         (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9, 0x9A, 0x87, 0xC6, 0x41))
        pointer = ctypes.c_wchar_p()
        shell32 = ctypes.windll.shell32
        shell32.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD,
                                                 wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        if shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None,
                                        ctypes.byref(pointer)) == 0 and pointer.value:
            path = Path(pointer.value)
            ctypes.windll.ole32.CoTaskMemFree(pointer)
            if path.is_dir():
                return path
    except (OSError, AttributeError, ValueError):
        pass
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _kind = winreg.QueryValueEx(key, "Desktop")
        path = Path(os.path.expandvars(str(value)))
        if path.is_dir():
            return path
    except (OSError, ValueError, TypeError):
        pass
    return None


def scan_desktop(desktop: Path) -> list[DesktopItem]:
    """Every entry directly on the desktop; unreadable entries are ignored."""
    desktop = Path(desktop)
    items: list[DesktopItem] = []
    try:
        with os.scandir(desktop) as iterator:
            entries = list(iterator)
    except OSError:
        return items
    hidden_bit = getattr(stat_module, "FILE_ATTRIBUTE_HIDDEN", 0x2)
    system_bit = getattr(stat_module, "FILE_ATTRIBUTE_SYSTEM", 0x4)
    reparse_bit = getattr(stat_module, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    for entry in entries:
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        attributes = getattr(info, "st_file_attributes", 0)
        hidden = bool(attributes & (hidden_bit | system_bit)) if attributes else entry.name.startswith(".")
        is_dir = entry.is_dir(follow_symlinks=False)
        shortcut = (not is_dir and entry.name.casefold().endswith(SHORTCUT_SUFFIXES)) \
            or bool(attributes & reparse_bit)
        items.append(DesktopItem(Path(entry.path), int(info.st_size), float(info.st_mtime),
                                 is_dir, hidden, shortcut))
    items.sort(key=lambda item: (item.is_dir, item.mtime, item.name.casefold()))
    return items


def exclusion_reason(item: DesktopItem, rules: TidyRules, now: float,
                     *, auto: bool) -> str | None:
    """Why this entry stays put, or None when it may be tidied."""
    name = item.name
    folded = name.casefold()
    if folded in BUILTIN_IGNORED_NAMES:
        return "Windows 파일"
    if folded in {value.casefold() for value in rules.exclude_names}:
        return "정리하지 않기로 한 파일"
    if any(fnmatch.fnmatchcase(folded, pattern.casefold()) for pattern in rules.exclude_globs):
        return "정리하지 않기로 한 이름"
    if Path(name).suffix.casefold() in rules.exclude_extensions:
        return "정리하지 않기로 한 확장자"
    if item.is_dir:
        return "폴더는 그대로"
    if item.hidden:
        return "숨김 파일"
    if rules.keep_shortcuts and item.shortcut:
        return "바로가기는 그대로"
    age_minutes = max(0.0, now - item.mtime) / 60.0
    if age_minutes < (rules.auto_min_age_minutes if auto else rules.manual_min_age_minutes):
        return "방금 만든 파일"
    if rules.keep_recent_days > 0 and age_minutes < rules.keep_recent_days * 24 * 60:
        days = f"{rules.keep_recent_days:g}"
        return f"최근 {days}일 파일"
    return None


def _shorten(name: str, folder: Path, taken: set[str]) -> Path | None:
    """A free destination inside *folder*, shortening the stem if the path is long."""
    stem, suffix = Path(name).stem, Path(name).suffix
    for number in range(1, 1000):
        candidate_stem = stem if number == 1 else f"{stem} ({number})"
        candidate = folder / f"{candidate_stem}{suffix}"
        if len(str(candidate)) > _MAX_DESTINATION_PATH:
            keep = _MAX_DESTINATION_PATH - len(str(folder)) - len(suffix) - 8
            if keep < 8:
                return None
            candidate = folder / f"{stem[:keep]}{suffix}"
            if len(str(candidate)) > _MAX_DESTINATION_PATH:
                return None
            candidate_stem = candidate.stem
        key = os.path.normcase(str(candidate))
        if key in taken or candidate.exists():
            continue
        taken.add(key)
        return candidate
    return None


def build_plan(desktop: Path, rules: TidyRules, *, now: float | None = None,
               auto: bool = False, limit: int | None = None,
               extra_excludes: Iterable[Path] = ()) -> TidyPlan:
    """Preview what a tidy run would do; nothing is changed here."""
    desktop = Path(desktop)
    rules = rules.normalized()
    now = time.time() if now is None else float(now)
    tidy_root = desktop / rules.folder_name
    plan = TidyPlan(desktop=desktop, tidy_root=tidy_root, rules=rules,
                    auto=auto, created_at=now)
    excludes = {os.path.normcase(str(Path(path))) for path in extra_excludes}
    eligible: list[DesktopItem] = []
    for item in scan_desktop(desktop):
        if _is_within(item.path, tidy_root) or os.path.normcase(str(item.path)) in excludes:
            continue
        if not item.is_dir:
            plan.file_count += 1
        reason = exclusion_reason(item, rules, now, auto=auto)
        if reason:
            plan.skipped.append(SkippedItem(item.path, reason))
            continue
        eligible.append(item)
    plan.eligible = len(eligible)
    plan.cluttered = plan.eligible >= rules.clutter_threshold
    if auto and not plan.cluttered:
        return plan
    eligible.sort(key=lambda item: (item.mtime, item.name.casefold()))
    if limit is not None:
        eligible = eligible[:max(0, int(limit))]
    taken: set[str] = set()
    for item in eligible:
        folder = tidy_root / category_for(item.name) if rules.organize_by_kind else tidy_root
        destination = _shorten(item.name, folder, taken)
        if destination is None:
            plan.skipped.append(SkippedItem(item.path, "이름이 너무 길어요"))
            continue
        plan.moves.append(PlannedMove(item.path, destination, category_for(item.name)))
    return plan


@dataclass
class UndoResult:
    restored: int = 0
    missing: int = 0
    blocked: int = 0
    journal: Path | None = None


@dataclass
class RunResult:
    moved: int = 0
    failed: int = 0
    failed_names: list[str] = field(default_factory=list)
    journal: Path | None = None
    cancelled: bool = False


def journal_dir(tidy_root: Path) -> Path:
    return Path(tidy_root) / JOURNAL_DIR_NAME


def _write_journal(tidy_root: Path, desktop: Path, moved: list[tuple[Path, Path]],
                   now: float) -> Path | None:
    if not moved:
        return None
    folder = journal_dir(tidy_root)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.fromtimestamp(now).strftime("%Y%m%d-%H%M%S")
        path = folder / f"{stamp}.json"
        suffix = 2
        while path.exists():
            path = folder / f"{stamp}-{suffix}.json"
            suffix += 1
        payload = {
            "schema": JOURNAL_SCHEMA,
            "created_at": datetime.fromtimestamp(now).isoformat(timespec="seconds"),
            "desktop": str(desktop),
            "tidy_root": str(tidy_root),
            "moves": [{"source": str(source), "destination": str(destination)}
                      for source, destination in moved],
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path
    except OSError:
        return None


def latest_journal(tidy_root: Path) -> Path | None:
    folder = journal_dir(tidy_root)
    try:
        files = sorted((p for p in folder.iterdir()
                        if p.is_file() and p.suffix == ".json"
                        and not p.name.endswith(".undone.json")), reverse=True)
    except OSError:
        return None
    return files[0] if files else None


def _move_file(source: Path, destination: Path) -> None:
    """Rename on one volume; copy only when Windows reports another device."""
    try:
        os.rename(source, destination)
    except OSError as exc:
        if getattr(exc, "winerror", None) != 17:  # ERROR_NOT_SAME_DEVICE
            raise
        shutil.copy2(source, destination)
        os.unlink(source)


class TidyExecutor:
    """Move planned files in small batches so the pet can keep animating."""

    def __init__(self, plan: TidyPlan, *, now: float | None = None):
        self.plan = plan
        self._now = float(time.time() if now is None else now)
        self._index = 0
        self._finished = False
        self.moved: list[tuple[Path, Path]] = []
        self.failed: list[tuple[Path, str]] = []
        self.result = RunResult()

    @property
    def done(self) -> bool:
        return self._index >= len(self.plan.moves)

    @property
    def remaining(self) -> int:
        return max(0, len(self.plan.moves) - self._index)

    def peek(self) -> PlannedMove | None:
        """The next planned file, without moving it."""
        return None if self.done else self.plan.moves[self._index]

    def step_one(self) -> tuple[PlannedMove, bool] | None:
        """Move exactly the next planned file; returns (move, moved) or None at the end."""
        if self.done:
            return None
        move = self.plan.moves[self._index]
        self._index += 1
        moved = False
        if not self.plan.desktop.is_dir():
            self._index = len(self.plan.moves)
        elif move.source.is_file():
            destination = move.destination
            try:
                if destination.exists():
                    taken = {os.path.normcase(str(destination))}
                    destination = _shorten(move.source.name, destination.parent, taken)
                    if destination is None:
                        raise OSError("목적지 이름을 만들 수 없어요")
                destination.parent.mkdir(parents=True, exist_ok=True)
                _move_file(move.source, destination)
            except OSError as exc:
                self.failed.append((move.source, str(exc)))
            else:
                self.moved.append((move.source, destination))
                moved = True
        if self.done:
            self._finish()
        return move, moved

    def step(self, limit: int = 3) -> bool:
        """Move up to *limit* files; returns True when the plan is finished."""
        if not self.plan.desktop.is_dir():
            self._index = len(self.plan.moves)
            return self._finish()
        for _ in range(max(1, int(limit))):
            if self.done:
                break
            self.step_one()
        if self.done:
            return self._finish()
        return False

    def _finish(self) -> bool:
        if not self._finished:
            self._finished = True
            self.result.moved = len(self.moved)
            self.result.failed = len(self.failed)
            self.result.failed_names = [path.name for path, _error in self.failed]
            self.result.journal = _write_journal(
                self.plan.tidy_root, self.plan.desktop, self.moved, self._now)
        return True

    def finish(self) -> RunResult:
        self._finish()
        return self.result

    def cancel(self) -> RunResult:
        self._finish()
        self.result.cancelled = True
        return self.result


def _read_journal(path: Path, tidy_root: Path) -> list[tuple[Path, Path]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != JOURNAL_SCHEMA:
        raise ValueError("지원하지 않는 정리 기록")
    root = Path(str(data.get("tidy_root", "")))
    if os.path.normcase(str(root)) != os.path.normcase(str(tidy_root)):
        raise ValueError("다른 폴더의 정리 기록")
    moves = []
    for entry in data.get("moves") or []:
        if not isinstance(entry, dict):
            raise ValueError("잘못된 정리 기록")
        source, destination = Path(str(entry.get("source"))), Path(str(entry.get("destination")))
        if not _is_within(destination, tidy_root) or not _is_within(source, Path(data["desktop"])):
            raise ValueError("정리 기록 경로가 범위를 벗어남")
        moves.append((source, destination))
    return moves


def undo_last(tidy_root: Path) -> UndoResult:
    """Move the newest journal's files back; never overwrites anything."""
    tidy_root = Path(tidy_root)
    journal = latest_journal(tidy_root)
    result = UndoResult(journal=journal)
    if journal is None:
        return result
    try:
        moves = _read_journal(journal, tidy_root)
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return result
    for source, destination in reversed(moves):
        if not destination.is_file():
            result.missing += 1
            continue
        if source.exists() or not source.parent.is_dir():
            result.blocked += 1
            continue
        try:
            _move_file(destination, source)
        except OSError:
            result.blocked += 1
            continue
        result.restored += 1
        try:
            if destination.parent != tidy_root and not any(destination.parent.iterdir()):
                destination.parent.rmdir()
        except OSError:
            pass
    if result.blocked == 0:
        try:
            journal.rename(journal.with_suffix(".undone.json"))
        except OSError:
            pass
    return result
