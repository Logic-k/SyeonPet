"""Desktop icon spots, so Syeon can walk from one icon to another.

Qt (and therefore the pet) works in logical screen pixels, while Windows
reports desktop item rectangles in physical pixels. ``desktop_icons`` reads the
real item rectangles from the shell's desktop list view (read-only, with a
remote buffer inside explorer.exe) and ``to_logical`` maps them onto the Qt
screens. Every helper fails soft: an unreadable desktop simply yields no spots
and the tidy run falls back to gesturing in place.
"""
from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass
from pathlib import Path

#: Where the shell keeps the desktop icons; Win10/11 put the DefView under
#: either Progman or a WorkerW window (wallpaper slideshow).
_LVM_FIRST = 0x1000
_LVM_GETITEMCOUNT = _LVM_FIRST + 4
_LVM_GETITEMPOSITION = _LVM_FIRST + 16
_LVM_GETITEMSPACING = _LVM_FIRST + 51
_LVM_GETITEMTEXTW = _LVM_FIRST + 115
_LVIF_TEXT = 0x0001
_PROCESS_ACCESS = 0x0008 | 0x0010 | 0x0020 | 0x0400  # VM_OPERATION | VM_READ | VM_WRITE | QUERY_INFORMATION
_MEM_COMMIT_RESERVE = 0x1000 | 0x2000
_PAGE_READWRITE = 0x04
_TEXT_LIMIT = 512
#: Remote scratch layout: [LVITEMW (88 bytes on x64)][POINT][text buffer].
_ITEM_OFFSET = 0
_POINT_OFFSET = 0x100
_TEXT_OFFSET = 0x200
_REMOTE_SIZE = 0x1000
_MAX_ICONS = 2000
#: How far below an icon's rectangle (in rectangle heights) the pet's feet
#: land so her body covers the icon instead of hanging above the screen.
ICON_FOOT_DROP = 0.45


@dataclass(frozen=True)
class IconSpot:
    """One desktop icon: its displayed label and screen rectangle (physical px)."""

    name: str
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(1, self.right - self.left)

    @property
    def height(self) -> int:
        return max(1, self.bottom - self.top)

    @property
    def stand_x(self) -> float:
        return self.left + self.width / 2

    @property
    def stand_y(self) -> float:
        return self.bottom + self.height * ICON_FOOT_DROP


if os.name == "nt":
    from ctypes import wintypes

    class _LVITEMW(ctypes.Structure):
        _fields_ = [
            ("mask", wintypes.UINT), ("iItem", ctypes.c_int), ("iSubItem", ctypes.c_int),
            ("state", wintypes.UINT), ("stateMask", wintypes.UINT),
            ("pszText", ctypes.c_void_p), ("cchTextMax", ctypes.c_int),
            ("iImage", ctypes.c_int), ("lParam", ctypes.c_ssize_t),
            ("iIndent", ctypes.c_int), ("iGroupId", ctypes.c_int),
            ("cColumns", wintypes.UINT), ("puColumns", ctypes.c_void_p),
            ("piColFmt", ctypes.c_void_p), ("iGroup", ctypes.c_int),
        ]

    class _MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]


def _user32():
    user32 = ctypes.windll.user32
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = ctypes.c_ssize_t
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowExW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.ClientToScreen.restype = wintypes.BOOL
    return user32


def _kernel32():
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.VirtualAllocEx.argtypes = [wintypes.HANDLE, wintypes.LPVOID, ctypes.c_size_t,
                                        wintypes.DWORD, wintypes.DWORD]
    kernel32.VirtualAllocEx.restype = wintypes.LPVOID
    kernel32.VirtualFreeEx.argtypes = [wintypes.HANDLE, wintypes.LPVOID, ctypes.c_size_t, wintypes.DWORD]
    kernel32.VirtualFreeEx.restype = wintypes.BOOL
    kernel32.ReadProcessMemory.argtypes = [wintypes.HANDLE, wintypes.LPCVOID, wintypes.LPVOID,
                                           ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    kernel32.ReadProcessMemory.restype = wintypes.BOOL
    kernel32.WriteProcessMemory.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.LPCVOID,
                                            ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    kernel32.WriteProcessMemory.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def _desktop_listview() -> int | None:
    """Handler of the shell's desktop icon list view, wherever it lives."""
    user32 = _user32()
    progman = user32.FindWindowW("Progman", None)
    defview = user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None) if progman else None
    if not defview:
        found: list[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _lparam):
            child = user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None)
            if child:
                found.append(child)
                return False
            return True

        user32.EnumWindows(visit, 0)
        defview = found[0] if found else None
    if not defview:
        return None
    return user32.FindWindowExW(defview, None, "SysListView32", None) or None


def desktop_icons() -> list[IconSpot]:
    """Displayed desktop icons with their screen rectangles (physical pixels)."""
    if os.name != "nt":
        return []
    user32, kernel32 = _user32(), _kernel32()
    listview = _desktop_listview()
    if not listview:
        return []
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(listview, ctypes.byref(pid))
    if not pid.value:
        return []
    process = kernel32.OpenProcess(_PROCESS_ACCESS, False, pid.value)
    if not process:
        return []
    remote = kernel32.VirtualAllocEx(process, None, _REMOTE_SIZE, _MEM_COMMIT_RESERVE, _PAGE_READWRITE)
    try:
        if not remote:
            return []
        count = int(user32.SendMessageW(listview, _LVM_GETITEMCOUNT, 0, 0))
        if count <= 0:
            return []
        spacing = int(user32.SendMessageW(listview, _LVM_GETITEMSPACING, 0, 0))
        cell_w, cell_h = (spacing & 0xFFFF), ((spacing >> 16) & 0xFFFF)
        if cell_w <= 0 or cell_h <= 0:
            cell_w = max(80, user32.GetSystemMetrics(38) * 2)
            cell_h = max(100, user32.GetSystemMetrics(39) * 2)
        origin = wintypes.POINT(0, 0)
        user32.ClientToScreen(listview, ctypes.byref(origin))
        read = ctypes.c_size_t(0)
        icons: list[IconSpot] = []
        for index in range(min(count, _MAX_ICONS)):
            where = int(remote) + _POINT_OFFSET
            if not user32.SendMessageW(listview, _LVM_GETITEMPOSITION, index, where):
                continue
            point = wintypes.POINT()
            if not kernel32.ReadProcessMemory(process, ctypes.c_void_p(where),
                                              ctypes.byref(point), ctypes.sizeof(point),
                                              ctypes.byref(read)):
                continue
            name = _item_text(user32, kernel32, process, listview, remote, index, read)
            if not name:
                continue
            left, top = point.x + origin.x, point.y + origin.y
            icons.append(IconSpot(name, left, top, left + cell_w, top + cell_h))
        return icons
    finally:
        if remote:
            kernel32.VirtualFreeEx(process, remote, 0, 0x8000)
        kernel32.CloseHandle(process)


def _item_text(user32, kernel32, process, listview, remote, index, read) -> str:
    item = _LVITEMW()
    item.mask = _LVIF_TEXT
    item.iItem = index
    item.iSubItem = 0
    item.pszText = int(remote) + _TEXT_OFFSET
    item.cchTextMax = _TEXT_LIMIT
    if not kernel32.WriteProcessMemory(process, ctypes.c_void_p(int(remote) + _ITEM_OFFSET),
                                       ctypes.byref(item), ctypes.sizeof(item), ctypes.byref(read)):
        return ""
    length = int(user32.SendMessageW(listview, _LVM_GETITEMTEXTW, index, int(remote) + _ITEM_OFFSET))
    if length <= 0:
        return ""
    length = min(length, _TEXT_LIMIT - 1)
    buffer = ctypes.create_unicode_buffer(length + 1)
    if not kernel32.ReadProcessMemory(process, ctypes.c_void_p(int(remote) + _TEXT_OFFSET), buffer,
                                      length * ctypes.sizeof(ctypes.c_wchar), ctypes.byref(read)):
        return ""
    return buffer.value


def physical_monitors() -> list[tuple[str, int, int, int, int]]:
    """(device, left, top, right, bottom) of every monitor in physical pixels."""
    if os.name != "nt":
        return []
    user32 = ctypes.windll.user32
    monitors: list[tuple[str, int, int, int, int]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                        ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    def visit(monitor, _hdc, _rect, _lparam):
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            rect = info.rcMonitor
            monitors.append((str(info.szDevice), rect.left, rect.top, rect.right, rect.bottom))
        return True

    user32.EnumDisplayMonitors.restype = wintypes.BOOL
    user32.EnumDisplayMonitors(None, None, visit, 0)
    return monitors


def _device_key(name: str) -> str:
    return str(name or "").replace("\\", "").casefold()


def to_logical(x: float, y: float,
               monitors: list[tuple[str, int, int, int, int]],
               screens: list[tuple[str, int, int, int, int]]) -> tuple[int, int]:
    """Map a physical screen point onto Qt's logical screen coordinates."""
    if not monitors or not screens:
        return int(round(x)), int(round(y))
    chosen = monitors[0]
    for monitor in monitors:
        _device, left, top, right, bottom = monitor
        if left <= x < right and top <= y < bottom:
            chosen = monitor
            break
    device, left, top, right, bottom = chosen
    screen = screens[0]
    key = _device_key(device)
    for candidate in screens:
        if _device_key(candidate[0]) == key:
            screen = candidate
            break
    _name, sx, sy, sw, sh = screen
    width = max(1, right - left)
    height = max(1, bottom - top)
    return (int(round(sx + (x - left) * sw / width)),
            int(round(sy + (y - top) * sh / height)))


def match_icon(points: dict[str, tuple[int, int]], filename: str) -> tuple[int, int] | None:
    """A point for *filename*, tolerating Explorer hiding known extensions."""
    if not points or not filename:
        return None
    folded = {key.casefold(): value for key, value in points.items()}
    wanted = filename.casefold()
    if wanted in folded:
        return folded[wanted]
    stem = Path(filename).stem.casefold()
    if stem in folded:
        return folded[stem]
    for key, value in points.items():
        if Path(key).stem.casefold() == stem:
            return value
    return None
