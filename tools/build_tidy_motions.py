"""Build the desktop-tidy 'carry', 'carry_walk' and 'putin' motions.

No new character art is drawn. The one-shot poses start from idle frame 0 and
use whole pixel row shifts (the same method as the petting 'nuzzle' motion), so
pixels, outfits and the feet line stay exact; 'carry_walk' loops six frames of
the existing walk row so Syeon can walk from icon to icon while holding the
papers. On top of those frames a small paper folder and an open box are
painted: Syeon carries the papers beside her, leans towards the box and puts
them in.

Writes assets/extra_motions/{carry,carry_walk,putin}/{sprite-sheet-alpha.png,manifest.json}.
Run with the embedded runtime:
    pythonw tools/build_tidy_motions.py
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "Lib" / "site-packages"))

from PySide6.QtCore import QPointF, QRectF  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

ASSETS = ROOT / "assets"
OUT = ASSETS / "extra_motions"
CELL = 256
SOURCE_INDEX = 0   # upright, eyes open, both wings down
FOOT_Y = 245       # lowest opaque row of the feet
BOX_X, BOX_Y = 192, 200
BOX_W, BOX_H = 56, 40

INK = QColor("#5b4f3f")
PAPER = QColor("#fffdf6")
PAPER_LINE = QColor("#b9b1a2")
FOLDER = QColor("#f6e3b4")
FOLDER_DARK = QColor("#e6cd93")
ACCENT = QColor("#8fb894")
BOX = QColor("#e2cba1")
BOX_DARK = QColor("#cdb07f")

#: lean in degrees, body row offset, folder bob, folder angle, how far the
#: folder travels towards the box, page opacity.
CARRY = (
    (0.0, 0, 0, -6, 0.0, 255),
    (2.0, 0, -2, -8, 0.0, 255),
    (4.0, 0, -3, -9, 0.0, 255),
    (1.5, 0, -1, -7, 0.0, 255),
    (-1.5, 0, -2, -5, 0.0, 255),
    (-3.5, 0, 0, -4, 0.0, 255),
)
PUTIN = (
    (2.0, 0, 0, -6, 0.0, 255),
    (4.0, 0, 0, -9, 14.0, 255),
    (6.0, 1, 0, -14, 30.0, 220),
    (6.0, 2, 0, -20, 44.0, 150),
    (4.0, 2, 0, -24, 54.0, 60),
    (1.0, 0, 0, 0, 0.0, 0),
)
#: walk-row frame index, folder bob in pixels, folder angle in degrees.
CARRY_WALK = (
    (0, 0, -6),
    (2, -2, -8),
    (4, -3, -9),
    (6, -1, -7),
    (8, -2, -5),
    (10, 0, -4),
)
CARRY_MS, PUTIN_MS, CARRY_WALK_MS = 150, 190, 110
#: Right edge of the idle frame's body; carry overlays sit relative to it.
IDLE_RIGHT = 194


def shear(frame: QImage, lean: float, dy: int = 0) -> QImage:
    """Shift each row sideways by whole pixels; nothing is resampled."""
    src = frame.convertToFormat(QImage.Format.Format_RGBA8888)
    width, height, stride = src.width(), src.height(), src.bytesPerLine()
    data = bytes(src.constBits())
    out = bytearray(width * 4 * height)
    slope = math.tan(math.radians(lean))
    for y in range(height):
        shift = round(slope * (FOOT_Y - y)) if y < FOOT_Y else 0
        row = data[y * stride:y * stride + width * 4]
        dropped = row[(width - shift) * 4:] if shift > 0 else row[:-shift * 4] if shift < 0 else b""
        if any(dropped[3::4]):
            raise SystemExit(f"lean {lean}: row {y} would lose opaque pixels at the edge")
        if shift > 0:
            row = bytes(shift * 4) + row[:(width - shift) * 4]
        elif shift < 0:
            row = row[-shift * 4:] + bytes(-shift * 4)
        target = y + dy
        if 0 <= target < height:
            out[target * width * 4:(target + 1) * width * 4] = row
    return QImage(bytes(out), width, height, width * 4, QImage.Format.Format_RGBA8888).copy()


def shift_at(y: float, lean: float) -> float:
    return round(math.tan(math.radians(lean)) * (FOOT_Y - y)) if y < FOOT_Y else 0.0


def draw_page(p: QPainter, x: float, y: float, angle: float, alpha: int) -> None:
    if alpha <= 0:
        return
    p.save()
    p.setOpacity(alpha / 255)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(x, y)
    p.rotate(angle)
    p.setPen(QPen(INK, 1.4))
    p.setBrush(PAPER)
    p.drawRoundedRect(QRectF(-13, -17, 26, 34), 2.0, 2.0)
    p.setPen(QPen(PAPER_LINE, 1.1))
    for index, width in enumerate((17, 13, 17, 10)):
        p.drawLine(QPointF(-8, -8 + index * 6), QPointF(-8 + width, -8 + index * 6))
    p.restore()


def draw_folder(p: QPainter, x: float, y: float, angle: float, alpha: int = 255) -> None:
    if alpha <= 0:
        return
    p.save()
    p.setOpacity(alpha / 255)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(x, y)
    p.rotate(angle)
    p.setPen(QPen(INK, 1.5))
    p.setBrush(FOLDER_DARK)
    p.drawRoundedRect(QRectF(-23, -15, 23, 7), 2.0, 2.0)
    p.setBrush(FOLDER)
    p.drawRoundedRect(QRectF(-23, -11, 46, 27), 2.5, 2.5)
    p.setPen(QPen(ACCENT, 1.5))
    p.drawLine(QPointF(-18, 10), QPointF(18, 10))
    p.restore()


def draw_box_back(p: QPainter) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(INK, 1.5))
    p.setBrush(BOX_DARK)
    p.drawRoundedRect(QRectF(BOX_X, BOX_Y, BOX_W, 11), 2.0, 2.0)
    p.restore()


def draw_box_front(p: QPainter) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(INK, 1.5))
    p.setBrush(BOX)
    p.drawRoundedRect(QRectF(BOX_X + 1, BOX_Y + 9, BOX_W - 2, BOX_H - 13), 2.5, 2.5)
    p.setPen(QPen(ACCENT, 1.7))
    p.drawLine(QPointF(BOX_X + 10, BOX_Y + 24), QPointF(BOX_X + BOX_W - 10, BOX_Y + 24))
    p.restore()


def draw_paper_in_box(p: QPainter) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(BOX_X + 26, BOX_Y + 6)
    p.rotate(-5)
    p.setPen(QPen(INK, 1.2))
    p.setBrush(PAPER)
    p.drawRoundedRect(QRectF(-12, -15, 24, 20), 1.5, 1.5)
    p.setPen(QPen(PAPER_LINE, 1.0))
    p.drawLine(QPointF(-6, -7), QPointF(5, -7))
    p.drawLine(QPointF(-6, -3), QPointF(2, -3))
    p.restore()


def carry_overlay(p: QPainter, lean: float, bob: int) -> None:
    dx = shift_at(190, lean)
    dy = shift_at(186, lean) + bob
    draw_page(p, 154 + dx, 176 + dy, -10 - lean * 0.5, 255)
    draw_folder(p, 158 + dx, 194 + dy, -6 - lean * 0.4)


def putin_overlay(p: QPainter, lean: float, travel: float, angle: float, alpha: int, dy: int) -> None:
    dx = shift_at(190, lean)
    body = shift_at(194, lean) + dy
    if alpha > 0:
        draw_page(p, 154 + dx + travel * 0.75, 176 + body + travel * 0.35,
                  angle + 2, alpha)
        draw_folder(p, 158 + dx + travel, 194 + body + travel * 0.35, angle, alpha)
    else:
        draw_paper_in_box(p)


def opaque_bounds(image: QImage) -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of the visible pixels; the atlas has slack."""
    src = image.convertToFormat(QImage.Format.Format_RGBA8888)
    width, height, stride = src.width(), src.height(), src.bytesPerLine()
    data = bytes(src.constBits())
    left, top, right, bottom = width, height, -1, -1
    for y in range(height):
        row = data[y * stride:y * stride + width * 4]
        alpha = row[3::4]
        if not any(alpha):
            continue
        first = next(index for index, value in enumerate(alpha) if value)
        last = width - 1 - next(index for index, value in enumerate(reversed(alpha)) if value)
        left, right = min(left, first), max(right, last)
        top, bottom = min(top, y), max(bottom, y)
    if right < 0:
        raise SystemExit("empty frame")
    return left, top, right, bottom


def carry_walk_overlay(p: QPainter, dx: float, bob: int, angle: float) -> None:
    draw_page(p, 154 + dx, 176 + bob, angle - 4.0, 255)
    draw_folder(p, 158 + dx, 194 + bob, angle)


def _write(name: str, frames: list[QImage], durations_ms: list[int], *, loop: bool,
           source: dict, method: str) -> dict:
    rects = [{"x": index * CELL, "y": 0, "w": CELL, "h": CELL} for index in range(len(frames))]
    folder = OUT / name
    folder.mkdir(parents=True, exist_ok=True)
    sheet_path = folder / "sprite-sheet-alpha.png"
    if not strip(frames).save(str(sheet_path)):
        raise SystemExit(f"could not write {sheet_path}")
    manifest = {
        "characterId": "syeon",
        "source": source,
        "method": method,
        "animation": {"cellWidth": CELL, "cellHeight": CELL, "columns": len(frames), "rows": {
            name: {"row": 0, "frames": len(frames), "durations_ms": durations_ms,
                   "loop": loop}}},
        "frame_layout": {"sheetWidth": CELL * len(frames), "sheetHeight": CELL, "cellWidth": CELL,
                         "cellHeight": CELL, "rows": {name: rects}},
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # The same checks the app and its asset test rely on.
    image = QImage(str(sheet_path))
    poses = set()
    for rect in rects:
        frame = image.copy(rect["x"], rect["y"], rect["w"], rect["h"])
        if frame.pixelColor(128, 128).alpha() <= 200:
            raise SystemExit(f"{name}: centre pixel is transparent")
        for pos in range(CELL):
            for x, y in ((pos, 0), (pos, CELL - 1), (0, pos), (CELL - 1, pos)):
                if frame.pixelColor(x, y).alpha():
                    raise SystemExit(f"{name}: pixel ({x}, {y}) touches the cell edge")
        poses.add(hashlib.sha256(bytes(frame.convertToFormat(
            QImage.Format.Format_RGBA8888).constBits())).hexdigest())
    if len(poses) < 5:
        raise SystemExit(f"{name}: only {len(poses)} distinct poses")
    print(f"wrote {sheet_path.relative_to(ROOT)} ({len(frames)} frames, {len(poses)} poses)")
    return manifest


def build(name: str, poses, durations_ms: int, source: QImage) -> dict:
    frames = []
    for pose in poses:
        lean, dy = pose[0], pose[1]
        image = shear(source, lean, dy)
        painter = QPainter(image)
        if name == "carry":
            draw_box_back(painter)
            carry_overlay(painter, lean, pose[2])
            draw_box_front(painter)
        else:
            _, _dy, _bob, angle, travel, alpha = pose
            draw_box_back(painter)
            putin_overlay(painter, lean, travel, angle, alpha, dy)
            draw_box_front(painter)
        painter.end()
        frames.append(image)
    return _write(
        name, frames, [durations_ms] * len(frames), loop=False,
        source={"sheet": "assets/sprite-sheet-alpha.png", "row": "idle", "frame": SOURCE_INDEX},
        method="whole-pixel row shear about the feet line plus a painted paper folder and box")


def build_carry_walk(walk_frames: list[QImage]) -> dict:
    frames = []
    for index, bob, angle in CARRY_WALK:
        image = walk_frames[index].copy()
        right = opaque_bounds(image)[2]
        painter = QPainter(image)
        carry_walk_overlay(painter, right - IDLE_RIGHT, bob, angle)
        painter.end()
        frames.append(image)
    return _write(
        "carry_walk", frames, [CARRY_WALK_MS] * len(frames), loop=True,
        source={"sheet": "assets/sprite-sheet-alpha.png", "row": "walk",
                "frames": [pose[0] for pose in CARRY_WALK]},
        method="walk row frames with the painted paper folder bobbing with each step")


def strip(frames: list[QImage]) -> QImage:
    """Place frames side by side with an exact byte copy (no painter blending)."""
    width = CELL * len(frames)
    out = bytearray(width * 4 * CELL)
    for index, frame in enumerate(frames):
        src = frame.convertToFormat(QImage.Format.Format_RGBA8888)
        data, stride = bytes(src.constBits()), src.bytesPerLine()
        for y in range(CELL):
            start = (y * width + index * CELL) * 4
            out[start:start + CELL * 4] = data[y * stride:y * stride + CELL * 4]
    return QImage(bytes(out), width, CELL, width * 4, QImage.Format.Format_RGBA8888).copy()


def main() -> None:
    app = QApplication.instance() or QApplication([])  # noqa: F841 - QPixmap needs it
    manifest = json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8"))
    atlas = QPixmap(str(ASSETS / "sprite-sheet-alpha.png"))

    def row(name: str) -> list[QImage]:
        frames = []
        for rect in manifest["frame_layout"]["rows"][name]:
            frames.append(atlas.copy(rect["x"], rect["y"], rect["w"], rect["h"]).toImage())
        return frames

    source = row("idle")[SOURCE_INDEX]
    build("carry", CARRY, CARRY_MS, source)
    build("putin", PUTIN, PUTIN_MS, source)
    build_carry_walk(row("walk"))


if __name__ == "__main__":
    main()
