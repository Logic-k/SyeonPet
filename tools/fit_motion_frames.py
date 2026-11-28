"""Measure Syeon's packaged frames and derive manifest.json's per-frame ``frame_fit``.

The sprite generator stretched every pose of a main-sheet row to the same box
height, so crouches came out big and stretched-out poses small, and box
centring pushed some poses sideways. This tool measures each frame's size as
sqrt(silhouette area ratio x head ratio[cheek span, leaf width]) against idle
frame 0, its floor line and how far face and feet together sit off centre, then
computes [scale, dx, dy] per frame (x' = scale*x + dx, after render_scale)
that restores one body size and re-centres pushed poses. Pixels are never
changed; PetWidget._frame_pm draws the fit after the outfit.

    pythonw tools/fit_motion_frames.py [--write] [--report out.md]
Without --write it prints the table and the before/after tolerance check.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import deque
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "Lib" / "site-packages")]

from PySide6.QtGui import QImage, QPainter
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from syeonpet.pet.sprite_bank import IDLE_PLAYBACK, LIESLEEP_PLAYBACK, SLEEP_PLAYBACK

ASSETS = ROOT / "assets"
EXTRA_SHEETS = ("thinking", "extra_motions/stretch", "extra_motions/bow", "extra_motions/nuzzle",
                "motion_bridges/sleep_bridge", "motion_bridges/turn_bridge")
SOLID = 128
SIDE = {"walk", "turn_bridge"}           # profile: leaf/cheek widths foreshorten
# Sized by silhouette area alone: profiles, and lying sleep whose head is turned
# into the pillow (cheeks and leaf foreshorten there too).
AREA_ONLY = SIDE | {"liesleep"}
# Packaged playback only shows these source frames; tolerance is checked on what plays.
PLAYED = {"idle": {i for i, _ in IDLE_PLAYBACK}, "sleep": {i for i, _ in SLEEP_PLAYBACK},
          "liesleep": {i for i, _ in LIESLEEP_PLAYBACK}}
NORMALISE = {"idle", "wave", "sleep", "drag", "celebrate", "jump", "dance", "liesleep"}
RECENTRE = {"idle", "wave", "sleep", "drag", "celebrate", "jump"}
NO_AXIS_CHECK = {"walk", "turn_bridge", "dance", "liesleep", "still", "sleep_bridge", "nuzzle"}
RENDER_SCALE = {"liesleep": 0.82, "still": 0.90}   # SpriteBank's packaged render_scale about (128, 245)
TOL_BASE, TOL_SIZE, TOL_AXIS, TOL_CROSS = 2, 0.04, 3.0, 0.05
SCALE_EPS, AXIS_EPS, CORRECT_TO = 0.015, 2.5, 0.035
TOP_MARGIN, SIDE_MARGIN = 12, 2          # keep the head clear of an open speech bubble
NOTE = ("Per-frame [scale, dx, dy] in cell pixels (x' = scale*x + dx, after render_scale), drawn after "
        "the outfit. The sprite generator stretched each pose to one box height; these restore one body "
        "size and re-centre poses its box centring pushed sideways. Made by tools/fit_motion_frames.py.")


def _components(points: set[int], width: int) -> list[list[int]]:
    """8-connected components of pixel indices, largest first."""
    out = []
    while points:
        start = points.pop()
        queue, comp = deque([start]), [start]
        while queue:
            p = queue.popleft()
            y, x = divmod(p, width)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    q = p + dy * width + dx
                    if (dy or dx) and 0 <= x + dx < width and q in points:
                        points.remove(q)
                        queue.append(q)
                        comp.append(q)
        out.append(comp)
    out.sort(key=len, reverse=True)
    return out


def measure(image: QImage) -> dict:
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = image.width(), image.height()
    data = bytes(image.constBits())
    solid, leaf, cheek = set(), set(), set()
    for p in range(w * h):
        r, g, b, a = data[p * 4:p * 4 + 4]
        if a >= SOLID:
            solid.add(p)
        if a > 150 and g > 100 and r < 140 and b < 100 and g > r * 1.3 and g > b * 1.5:
            leaf.add(p)
        if a > 160 and r > 180 and b > 130 and r - g > 20 and abs(r - b) < 85:
            cheek.add(p)
    comps = _components(solid, w)
    body = [c for i, c in enumerate(comps) if i == 0 or len(c) >= 0.15 * len(comps[0])]
    pts = [p for c in body for p in c]
    ys, xs = [p // w for p in pts], [p % w for p in pts]
    top, bottom, left, right = min(ys), max(ys), min(xs), max(xs)
    feet = [x for x, y in zip(xs, ys) if y >= bottom - 11]
    leaves = _components(leaf, w)
    leaf_w = None
    if leaves and len(leaves[0]) >= 20:
        lx = [p % w for p in leaves[0]]
        leaf_w = max(lx) - min(lx) + 1
    cheeks = [c for c in _components(cheek, w) if len(c) >= 45][:2]
    centres = [(sum(p % w for p in c) / len(c), sum(p // w for p in c) / len(c)) for c in cheeks]
    return {"box": [left, top, right, bottom], "area": len(pts), "baseline": bottom,
            "cx": (left + right) / 2, "foot_cx": sum(feet) / len(feet), "leaf_w": leaf_w,
            "cheeks": centres,
            "cheek_span": abs(centres[0][0] - centres[1][0]) if len(centres) == 2 else None}


def load_frames() -> dict[str, list[QImage]]:
    rows: dict[str, list[QImage]] = {}
    for folder in [ASSETS, *(ASSETS / s for s in EXTRA_SHEETS)]:
        manifest = folder / "manifest.json"
        if not manifest.is_file():
            continue
        sheet = QImage(str(folder / "sprite-sheet-alpha.png"))
        layout = json.loads(manifest.read_text(encoding="utf-8"))["frame_layout"]["rows"]
        for state, rects in layout.items():
            rows[state] = [sheet.copy(r["x"], r["y"], r["w"], r["h"]) for r in rects]
    return rows


def scaled_geometry(m: dict, state: str) -> dict:
    rs = RENDER_SCALE.get(state)
    if not rs:
        return m
    f = lambda v, anchor: anchor + rs * (v - anchor)
    l, t, r, b = m["box"]
    return {**m, "box": [f(l, 128), f(t, 245), f(r, 128), f(b, 245)], "baseline": f(m["baseline"], 245),
            "area": m["area"] * rs * rs, "cheek_span": m["cheek_span"] and m["cheek_span"] * rs,
            "leaf_w": m["leaf_w"] and m["leaf_w"] * rs,
            "cheeks": [(f(x, 128), f(y, 245)) for x, y in m["cheeks"]],
            "foot_cx": f(m["foot_cx"], 128), "cx": f(m["cx"], 128)}


def size_metric(m: dict, ref: dict, state: str) -> float:
    area = math.sqrt(m["area"] / ref["area"])
    if state in AREA_ONLY:
        return area
    head = []
    if m["cheek_span"] and m["cheek_span"] > 0.6 * ref["cheek_span"]:
        head.append(m["cheek_span"] / ref["cheek_span"])
    if m["leaf_w"]:
        head.append(m["leaf_w"] / ref["leaf_w"])
    return math.sqrt(area * math.prod(head) ** (1 / len(head))) if head else area


def face_x(m: dict, state: str) -> float:
    """Where the body hangs from: mid-cheeks, else the feet (or the box when dangling)."""
    if len(m["cheeks"]) == 2:
        return (m["cheeks"][0][0] + m["cheeks"][1][0]) / 2
    return m["cx"] if state == "drag" else m["foot_cx"]


def body_shift(m: dict, state: str, face_ref: float, foot_ref: float) -> float:
    """How far the whole figure sits off its references.

    Box centring moved face and feet together; a kick (celebrate) moves only the
    feet and a head tilt (thinking, nuzzle) only the face, so only the offset
    the two share counts. Dangling feet (drag) do not count at all.
    """
    face = face_x(m, state) - face_ref
    if state == "drag" or len(m["cheeks"]) != 2:
        return face
    feet = m["foot_cx"] - foot_ref
    if face * feet <= 0:
        return 0.0
    return face if abs(face) < abs(feet) else feet


def median(values):
    s = sorted(values)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def compute_fits(data: dict) -> dict:
    ref = data["idle"][0]
    fits = {}
    for state, frames in data.items():
        geo = [scaled_geometry(m, state) for m in frames]
        sizes = [size_metric(g, ref, state) for g in geo]
        med = median(sizes)
        caps, axes = [], []
        for g in geo:
            l, t, r, b = g["box"]
            ax = face_x(g, state) if state not in RENDER_SCALE else (l + r) / 2
            axes.append(ax)
            caps.append(min((g["baseline"] - TOP_MARGIN) / max(1, g["baseline"] - t),
                            (ax - SIDE_MARGIN) / max(1, ax - l),
                            (255 - SIDE_MARGIN - ax) / max(1, r - ax)))
        if state == "liesleep":          # meet the sleep bridge's last pose
            target = size_metric(data["sleep_bridge"][5], ref, "liesleep")
        elif state in NORMALISE:         # idle size, lowered only as far as the cell top forces
            target = min(1.0, min(c * s for c, s in zip(caps, sizes)) * (1 + CORRECT_TO))
        else:
            target = med
        row = []
        for g, size, cap, ax in zip(geo, sizes, caps, axes):
            shift = body_shift(g, state, 128.0, 128.0) if state in RECENTRE else 0.0
            s = target / size
            if state not in NORMALISE:   # minimal fix: only outliers, only to the tolerance edge
                lo, hi = med * (1 - CORRECT_TO), med * (1 + CORRECT_TO)
                s = 1.0 if lo <= size <= hi else (lo if size < lo else hi) / size
            s = min(s, cap)
            if abs(s - 1) <= (SCALE_EPS if state in NORMALISE else 0.004):
                s = 1.0
            goal = ax - shift if abs(shift) > AXIS_EPS else ax   # scale about the face, then re-centre
            dx, dy = goal - s * ax, g["baseline"] - s * g["baseline"]
            if s == 1.0:
                dx, dy = float(round(dx)), 0.0
            row.append([round(s, 4), round(dx, 2), round(dy, 2)])
        fits[state] = row
    return fits


def render(image: QImage, state: str, fit) -> QImage:
    """The frame as PetWidget._frame_pm draws it (render_scale, then fit)."""
    out = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    s, dx, dy = fit
    p.translate(dx, dy)
    p.scale(s, s)
    if state in RENDER_SCALE:
        rs = RENDER_SCALE[state]
        p.translate(128, 245)
        p.scale(rs, rs)
        p.translate(-128, -245)
    p.drawImage(0, 0, image)
    p.end()
    return out


def check(data: dict, title: str, drawn: bool) -> tuple[list[str], int]:
    ref = data["idle"][0]
    lines = [f"\n## {title}\n", "| motion | frames | size median (idle=1) | size spread | floor spread | axis spread | outside tolerance |",
             "|---|---|---|---|---|---|---|"]
    bad_total = 0
    for state, frames in data.items():
        if state in PLAYED:
            frames = [m for i, m in enumerate(frames) if i in PLAYED[state]]
        geo = frames if drawn else [scaled_geometry(m, state) for m in frames]
        sizes = [size_metric(g, ref, state) for g in geo]
        med, bmed = median(sizes), median([g["baseline"] for g in geo])
        face_ref = median([face_x(g, state) for g in geo])
        foot_ref = median([g["foot_cx"] for g in geo])
        axes = [body_shift(g, state, face_ref, foot_ref) for g in geo]
        amed = 0.0
        bad = []
        for i, (sz, g, ax) in enumerate(zip(sizes, geo, axes)):
            why = []
            if abs(sz / med - 1) > TOL_SIZE:
                why.append(f"size {sz / med - 1:+.0%}")
            if abs(g["baseline"] - bmed) > TOL_BASE:
                why.append(f"floor {g['baseline'] - bmed:+.0f}px")
            if state not in NO_AXIS_CHECK and abs(ax - amed) > TOL_AXIS:
                why.append(f"axis {ax - amed:+.0f}px")
            if why:
                bad.append(f"{i}({', '.join(why)})")
        cross = state not in SIDE | {"liesleep", "still", "sleep_bridge"} and abs(med - 1) > TOL_CROSS
        bad_total += len(bad) + cross
        spread_a = "-" if state in NO_AXIS_CHECK else f"{max(abs(a - amed) for a in axes):.1f}px"
        lines.append(f"| {state} | {len(frames)} | {med:.3f}{' (vs idle!)' if cross else ''} | "
                     f"{max(abs(s / med - 1) for s in sizes):.1%} | "
                     f"{max(abs(g['baseline'] - bmed) for g in geo):.0f}px | {spread_a} | {'; '.join(bad) or '-'} |")
    lines.append(f"\noutside tolerance: **{bad_total}**")
    return lines, bad_total


def write_manifest(fits: dict) -> None:
    path = ASSETS / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    table = {s: rows for s, rows in fits.items() if any(r != [1.0, 0.0, 0.0] for r in rows)}
    manifest.pop("frame_fit", None)
    manifest["frame_fit_note"] = NOTE
    manifest["frame_fit"] = "@@FIT@@"
    text = json.dumps(manifest, indent=2, ensure_ascii=False)
    body = [f'    "{s}": [\n' + ",\n".join(f"      [{', '.join(json.dumps(v) for v in r)}]" for r in rows) + "\n    ]"
            for s, rows in table.items()]
    text = text.replace('"@@FIT@@"', "{\n" + ",\n".join(body) + "\n  }")
    assert json.loads(text)["frame_fit"] == table
    path.write_text(text, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="store the fits in assets/manifest.json")
    parser.add_argument("--report", type=Path, help="also write the tables to this markdown file")
    args = parser.parse_args()
    QApplication.instance() or QApplication([])
    frames = load_frames()
    before = {s: [measure(f) for f in fs] for s, fs in frames.items()}
    fits = compute_fits(before)
    after = {s: [measure(render(f, s, fit)) for f, fit in zip(fs, fits[s])] for s, fs in frames.items()}
    lines = ["# Syeon frame fit (256px cell)", "",
             f"Tolerance: within a motion size +-{TOL_SIZE:.0%}, floor +-{TOL_BASE}px, body axis +-{TOL_AXIS:.0f}px "
             f"(not for dance/walk/lying/bridges/nuzzle); front-facing motions' median within +-{TOL_CROSS:.0%} of idle."]
    table_before, _ = check(before, "now", drawn=False)
    table_after, remaining = check(after, "with frame_fit", drawn=True)
    lines += table_before + table_after
    current = json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8")).get("frame_fit", {})
    wanted = {s: rows for s, rows in fits.items() if any(r != [1.0, 0.0, 0.0] for r in rows)}
    lines.append(f"\nmanifest frame_fit {'matches' if current == wanted else 'DIFFERS from'} this measurement.")
    report = "\n".join(lines)
    if args.report:
        args.report.write_text(report, encoding="utf-8")
    if args.write:
        write_manifest(fits)
    if sys.stdout:
        print(report)
    raise SystemExit(1 if remaining else 0)


if __name__ == "__main__":
    main()
