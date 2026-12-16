"""SpriteBank atlas loader and frame animation repository.

Loads sprite-sheet-alpha.png + manifest.json emitted by sprite-gen compose-atlas,
and manages packaged playback sequences and optional motion bridge rows.
Also houses math/physics helpers for PetWidget.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import time

from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QPainter, QPixmap, QRegion

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
ASSETS = ROOT / "assets"

# Packaged playback as (source frame, ms). Idle holds one pose and lets the
# procedural breath carry it, with a blink (the ^^ frame) every few seconds and
# a rare sideways glance; sleep nods slowly from the slumped frames only, so the
# "zzz" no longer pops in and out with the upright first frame. Lying sleep stays
# in the pose the sleep bridge ends on (frames 0, 2, 4); frames 1, 3, 5 are a
# taller, curled pose that made the body pump up and down every second.
IDLE_PLAYBACK = ((0, 3400), (2, 140), (0, 4000), (6, 900), (0, 2800),
                 (2, 130), (0, 180), (2, 130), (0, 3600))
SLEEP_PLAYBACK = ((1, 700), (2, 650), (3, 1300), (2, 650))
LIESLEEP_PLAYBACK = ((0, 800), (2, 700), (4, 1100), (2, 700))
# Breaths per radian of the monotonic clock: a resting breath is about 4 s,
# a sleeping one about 5 s, a dangling one quicker.
BREATH_RATE = {"idle": 1.5, "sleep": 1.2, "liesleep": 1.2, "drag": 2.0}
TRANSITION_MS = {"landing": 300.0, "walk_start": 300.0, "walk_stop": 340.0}


class SpriteBank:
    """Loads sprite-sheet-alpha.png + manifest.json emitted by sprite-gen compose-atlas."""

    def __init__(self, assets: Path = ASSETS):
        self.assets_dir = Path(assets)
        self.sheet = QPixmap(str(self.assets_dir / "sprite-sheet-alpha.png"))
        manifest = json.loads((self.assets_dir / "manifest.json").read_text(encoding="utf-8"))
        self._frame_fit = manifest.get("frame_fit")
        layout = manifest["frame_layout"]["rows"]
        anim = manifest["animation"]["rows"]
        self.states: dict[str, dict] = {}
        for name, rects in layout.items():
            meta = anim.get(name, {})
            frames = [self.sheet.copy(r["x"], r["y"], r["w"], r["h"]) for r in rects]
            durations = meta.get("durations_ms") or [1000 // meta.get("fps", 8)] * len(frames)
            self.states[name] = {
                "frames": frames,
                "durations": durations,
                "loop": bool(meta.get("loop", True)),
            }
        self._load_optional_thinking(self.assets_dir)
        for state in ("stretch", "bow", "nuzzle", "carry", "putin"):
            self._load_optional_row(self.assets_dir / "extra_motions" / state, state, loop=False)
        self._load_optional_row(self.assets_dir / "extra_motions" / "carry_walk", "carry_walk", loop=True)
        self._load_motion_bridges(self.assets_dir)
        if self.assets_dir.resolve() == ASSETS.resolve():
            self._apply_packaged_playback()

    def _load_motion_bridges(self, assets: Path) -> None:
        for state, reverse in (("sleep_bridge", "wake_bridge"),
                               ("turn_bridge", "turn_front")):
            self._load_optional_row(assets / "motion_bridges" / state, state, loop=False)
            if state in self.states:
                source = self.states[state]
                self.states[reverse] = {
                    "frames": list(reversed(source["frames"])),
                    "durations": list(reversed(source["durations"])),
                    "loop": False,
                }

    def _apply_packaged_playback(self) -> None:
        if "thinking" in self.states:
            self.states["thinking"]["render_offset_y"] = 11
        for state, scale in (("liesleep", 0.82), ("still", 0.90)):
            if state in self.states:
                self.states[state]["render_scale"] = scale
                self.states[state]["render_anchor"] = (128, 245)
        self._apply_frame_fits()
        sequences = [("idle", tuple(i for i, _ in IDLE_PLAYBACK), 8),
                     ("sleep", tuple(i for i, _ in SLEEP_PLAYBACK), 4),
                     ("liesleep", tuple(i for i, _ in LIESLEEP_PLAYBACK), 6),
                     ("stretch", (0, 1, 2, 3, 2, 4, 5), 6),
                     ("bow", (0, 1, 2, 3, 2, 4, 5), 6)]
        for state, sequence, count in sequences:
            meta = self.states.get(state)
            if meta is None or len(meta["frames"]) != count:
                continue
            durations = [meta["durations"][i % len(meta["durations"])] for i in sequence]
            if state == "idle":
                durations = [ms for _, ms in IDLE_PLAYBACK]
            elif state == "sleep":
                durations = [ms for _, ms in SLEEP_PLAYBACK]
            elif state == "liesleep":
                durations = [ms for _, ms in LIESLEEP_PLAYBACK]
            else:
                durations[4] = 140
            meta["playback"] = {
                "frames": [meta["frames"][i] for i in sequence],
                "durations": durations,
                "loop": meta["loop"],
                "source_indices": sequence,
                **{k: meta[k] for k in ("render_scale", "render_anchor") if k in meta},
                **({"fit": [meta["fit"][i] for i in sequence]} if "fit" in meta else {}),
            }

    def _apply_frame_fits(self) -> None:
        """Per-frame (scale, dx, dy) from the manifest's ``frame_fit``.

        The sprite generator stretched every pose of a row to one box height, so
        crouches grew and stretched-out poses shrank. These cell-pixel fits
        (x' = scale * x + dx after any render_scale) restore one body size and
        re-centre poses its box centring pushed sideways. Pixels, hashes and
        outfits stay untouched: the fit is drawn after the outfit.
        """
        table = self._frame_fit if isinstance(self._frame_fit, dict) else {}
        for state, rows in table.items():
            meta = self.states.get(state)
            if meta is None or not isinstance(rows, list) or len(rows) != len(meta["frames"]):
                continue
            fits = []
            for row in rows:
                if (not isinstance(row, list) or len(row) != 3
                        or any(type(v) not in (int, float) or not math.isfinite(v) for v in row)
                        or not 0.5 <= row[0] <= 1.5 or abs(row[1]) > 128 or abs(row[2]) > 128):
                    break
                fits.append((float(row[0]), float(row[1]), float(row[2])))
            else:
                if any(fit != (1.0, 0.0, 0.0) for fit in fits):
                    meta["fit"] = fits
        for source, reverse in (("sleep_bridge", "wake_bridge"), ("turn_bridge", "turn_front")):
            if "fit" in self.states.get(source, {}) and reverse in self.states:
                self.states[reverse]["fit"] = list(reversed(self.states[source]["fit"]))

    def _load_optional_thinking(self, assets: Path) -> None:
        self._load_optional_row(assets / "thinking", "thinking", loop=True)

    def _load_optional_row(self, folder: Path, state: str, *, loop: bool) -> None:
        try:
            manifest_file = folder / "manifest.json"
            if not manifest_file.is_file():
                return
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
            sheet = QPixmap(str(folder / "sprite-sheet-alpha.png"))
            if sheet.isNull():
                return
            layout = manifest["frame_layout"]["rows"][state]
            meta = manifest["animation"]["rows"][state]
            durations = meta["durations_ms"]
            if (not isinstance(layout, list) or len(layout) != 6
                    or meta.get("frames") != 6 or meta.get("loop") is not loop
                    or not isinstance(durations, list) or len(durations) != 6
                    or any(type(d) is not int or d <= 0 or d > 10000 for d in durations)):
                return
            frames = []
            size = None
            for rect in layout:
                x, y, w, h = (rect[k] for k in ("x", "y", "w", "h"))
                if (any(type(v) is not int for v in (x, y, w, h))
                        or min(x, y) < 0 or min(w, h) <= 0
                        or x + w > sheet.width() or y + h > sheet.height()):
                    return
                if size is None:
                    size = (w, h)
                elif size != (w, h):
                    return
                frame = sheet.copy(x, y, w, h)
                if frame.isNull() or QRegion(frame.mask()).isEmpty():
                    return
                frames.append(frame)
            self.states[state] = {"frames": frames, "durations": list(durations), "loop": loop}
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            return

    def has(self, state: str) -> bool:
        return state in self.states


def compute_mask_region(scaled_pm: QPixmap, state: str, facing_left: bool,
                        idx: int, motion_amp: float, reduced_motion: bool,
                        display_size: int, transition_kind: str | None,
                        cache: dict) -> QRegion:
    amp = min(max(motion_amp, 0.0), 2.0) if not reduced_motion and math.isfinite(motion_amp) else 0.0
    padding = 0
    if state == "walk":
        padding = math.ceil(1.2 * display_size * math.sin(math.radians(1.4 * amp)) + 2.5 * amp + 1) if amp else 0
    elif state == "dance":
        padding = math.ceil(1.2 * display_size * math.sin(math.radians(3 * amp)) + 1) if amp else 0
    elif state in ("idle", "sleep", "liesleep", "drag"):
        padding = math.ceil(0.012 * display_size * amp + 1) if amp else 0
    if transition_kind is not None and amp:
        padding += math.ceil(0.06 * display_size * amp + 2)
    key = (state, idx, facing_left, padding)
    region = cache.get(key)
    if region is None:
        region = QRegion(scaled_pm.mask())
        if padding:
            grown, reach = QRegion(region), 0
            while reach < padding:
                step = min(2 * reach + 1, padding - reach)
                b1 = QRegion(grown)
                grown |= b1.translated(step, 0) | b1.translated(-step, 0)
                b2 = QRegion(grown)
                grown |= b2.translated(0, step) | b2.translated(0, -step)
                reach += step
            region = grown
        cache[key] = region
    return QRegion(region)


def transition_envelope(kind: str, t: float) -> float:
    """0..1..0 over a transition; landing squashes fast and eases back slowly."""
    t = min(1.0, max(0.0, t))
    if kind == "landing":
        if t < 0.3:
            u = t / 0.3
            return u * u * (3 - 2 * u)
        return 0.5 * (1 + math.cos(math.pi * (t - 0.3) / 0.7))
    return math.sin(math.pi * t) ** 2


def compute_proc_fx(state: str, motion_amp: float, reduced_motion: bool,
                    facing_left: bool, phase: float,
                    transition_kind: str | None,
                    transition_elapsed: float, transition_duration: float) -> tuple[float, float, float, float, float]:
    a = motion_amp
    if reduced_motion or not math.isfinite(a) or a <= 0 or state == "still":
        return 1.0, 1.0, 0.0, 0.0, 0.0
    a = min(a, 2.0)
    if state == "walk":
        bob = abs(math.sin(phase * 2 * math.pi * 2))
        res = (1.0, 1.0, math.sin(phase * 2 * math.pi * 2) * 1.4 * a, 0.0, -2.5 * bob * a)
    elif state == "dance":
        res = (1.0, 1.0, math.sin(phase * 2 * math.pi) * 3.0 * a, 0.0, 0.0)
    elif state in BREATH_RATE:
        b = math.sin(time.monotonic() * BREATH_RATE[state]) * a
        res = (1.0 + 0.008 * b, 1.0 + 0.012 * b, 0.0, 0.0, 0.0)
    else:
        res = (1.0, 1.0, 0.0, 0.0, 0.0)
    if transition_kind is None or transition_duration <= 0:
        return res
    env = transition_envelope(transition_kind, transition_elapsed / transition_duration) * a
    sx, sy, rot, dx, dy = res
    fac = -1 if facing_left else 1
    if transition_kind == "landing":
        sx, sy = sx + 0.025 * env, sy - 0.032 * env
    elif transition_kind == "walk_start":
        sx, sy, rot = sx - 0.01 * env, sy + 0.014 * env, rot + 1.0 * fac * env
    elif transition_kind == "walk_stop":
        sx, sy, rot = sx + 0.01 * env, sy - 0.014 * env, rot - 0.6 * fac * env
    return sx, sy, rot, dx, dy


def blend_pixmaps(current: QPixmap, incoming: QPixmap, t: float) -> QPixmap:
    def weighted(src: QPixmap, w: float) -> QPixmap:
        img = src.copy()
        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        p.fillRect(img.rect(), QColor(0, 0, 0, round(255 * w)))
        p.end()
        return img
    c1, c2 = weighted(current, 1.0 - t), weighted(incoming, t)
    p = QPainter(c1)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
    p.drawPixmap((current.width() - incoming.width()) // 2, current.height() - incoming.height(), c2)
    p.end()
    return c1


def integrate_physics_step(pet, dt: float) -> bool:
    if not math.isfinite(dt) or dt <= 0:
        return False
    dt = min(dt, pet.MAX_PHYSICS_STEP)
    floor = pet.ground_y() - pet.height()
    if pet._physics_position is None or pet.pos() != pet._physics_anchor:
        pet._physics_position = QPointF(pet.pos())
        if pet.y() < floor or pet.vy != 0:
            pet._physics_grounded = False
    pos = QPointF(pet._physics_position)
    bounds = pet.screen_bounds()
    landed = False
    pos.setY(min(pos.y(), floor))
    flight_y = pos.y() + pet.vy * dt + 0.5 * pet.GRAVITY * dt * dt
    if flight_y < floor:
        pet._physics_grounded = False
        pos += QPointF(pet.vx * dt, pet.vy * dt + 0.5 * pet.GRAVITY * dt * dt)
        pet.vy += pet.GRAVITY * dt
    else:
        impact = (-pet.vy + math.sqrt(pet.vy * pet.vy + 2 * pet.GRAVITY * (floor - pos.y()))) / pet.GRAVITY
        impact = max(0.0, min(dt, impact))
        pos.setX(pos.x() + pet.vx * impact)
        pos.setY(floor)
        pet.vy += pet.GRAVITY * impact
        remaining = dt - impact
        if pet.vy > 240:
            pet._physics_grounded = False
            pet.vy = -pet.vy * pet.BOUNCE
            pet.vx *= 0.7
            pos += QPointF(pet.vx * remaining, pet.vy * remaining + 0.5 * pet.GRAVITY * remaining * remaining)
            pet.vy += pet.GRAVITY * remaining
        else:
            if not pet._physics_grounded:
                pet.play_transition("landing")
            pet._physics_grounded = True
            pet.vy = 0.0
            friction = -60.0 * math.log(pet.GROUND_FRICTION)
            decay = math.exp(-friction * remaining)
            pos.setX(pos.x() + pet.vx * (1.0 - decay) / friction)
            pet.vx *= decay
            landed = abs(pet.vx) < 12
    pos.setX(max(bounds.left() - 20, min(pos.x(), bounds.right() - pet.width() + 20)))
    pet._physics_position = pos
    pet._physics_anchor = pos.toPoint()
    pet.move(pet._physics_anchor)
    return landed

