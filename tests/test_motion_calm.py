"""Calm motion: one body size per motion, a nearly still idle, eased hand-overs."""
import math
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QApplication

from pet import ASSETS, PetWidget, SpriteBank
from syeonpet.pet.sprite_bank import (IDLE_PLAYBACK, TRANSITION_MS, compute_proc_fx,
                                      transition_envelope)
from test_pet_motion import FakeBank
import wardrobe_presets
from wardrobe_presets import find_green_leaf_bounds


def pixels(pm: QPixmap) -> bytes:
    return bytes(pm.toImage().convertToFormat(QImage.Format.Format_RGBA8888).constBits())


def box(pm: QPixmap):
    return QRegion(pm.mask()).boundingRect()


def leaf_width(pm: QPixmap) -> int:
    left, _top, right, _bottom = find_green_leaf_bounds(pixels(pm), 256, 256)
    return right - left + 1


def silhouette(pm: QPixmap) -> dict:
    """Alpha >= 64 box, area and centre x of the whole body and of its lower 60%."""
    image = pm.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    w, bpl, data = image.width(), image.bytesPerLine(), bytes(image.constBits())
    rows = {}
    for y in range(image.height()):
        xs = [x for x, a in enumerate(data[y * bpl + 3:y * bpl + w * 4:4]) if a >= 64]
        if xs:
            rows[y] = xs
    top, bottom = min(rows), max(rows)
    low_from = top + 0.4 * (bottom - top + 1)
    area = sum(len(xs) for xs in rows.values())
    low = [x for y, xs in rows.items() if y >= low_from for x in xs]
    return {"height": bottom - top + 1, "area": area,
            "cx": sum(sum(xs) for xs in rows.values()) / area, "cx_low": sum(low) / len(low)}


def changed_centroid(a: QPixmap, b: QPixmap):
    """Centre of the pixels the outfit clearly changes (not faint resampling fringes)."""
    pa, pb = pixels(a), pixels(b)
    xs = ys = n = 0
    for i in range(0, len(pa), 4):
        if (max(abs(pa[i + k] - pb[i + k]) for k in range(4)) > 40
                and max(pa[i + 3], pb[i + 3]) > 128):
            p = i // 4
            xs, ys, n = xs + p % 256, ys + p // 256, n + 1
    return xs / n, ys / n, n


class PackagedFitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.bank = SpriteBank(ASSETS)

    def setUp(self):
        self.pet = PetWidget(self.bank, display_size=168)
        self.pet.tick.stop()
        self.pet.wardrobe_choice = "original"

    def tearDown(self):
        self.pet.close()
        self.app.processEvents()

    def fitted(self):
        for state in self.bank.states:
            meta = self.pet._animation_meta(state)
            for index, fit in enumerate(meta.get("fit") or ()):
                if fit != (1.0, 0.0, 0.0):
                    yield state, index, meta, fit

    def test_fitted_frames_keep_feet_on_the_floor_and_the_head_in_the_cell(self):
        seen = set()
        for state, index, meta, (scale, _dx, _dy) in self.fitted():
            with self.subTest(state=state, index=index):
                source = meta["frames"][index]
                rendered = self.pet._frame_pm(index, state, False)
                before, after = box(source), box(rendered)
                self.assertEqual(rendered.size(), source.size())
                self.assertLessEqual(abs(after.bottom() - before.bottom()), 2)
                self.assertGreaterEqual(after.top(), 10)
                self.assertGreaterEqual(after.left(), 1)
                self.assertLessEqual(after.right(), 254)
                expected = scale * meta.get("render_scale", 1.0)
                self.assertAlmostEqual(after.height() / before.height(), expected, delta=.03)
                seen.add(state)
        # idle's playback only uses unfitted poses; its two fitted frames are unused.
        self.assertTrue({"wave", "sleep", "drag", "celebrate", "jump", "dance",
                         "liesleep", "sleep_bridge", "wake_bridge"} <= seen, seen)

    def test_head_size_stays_with_idle_through_every_motion(self):
        # Leaf width tracks head size; the generator's per-pose stretch made
        # it swing from -20% (drag) to +25% (jump crouch) before the fit.
        reference = leaf_width(self.pet._frame_pm(0, "idle", False))
        for state in ("idle", "wave", "sleep", "drag", "celebrate", "jump", "dance"):
            meta = self.pet._animation_meta(state)
            for index in range(len(meta["frames"])):
                with self.subTest(state=state, index=index):
                    width = leaf_width(self.pet._frame_pm(index, state, False))
                    self.assertLess(abs(width / reference - 1), .12, width)

    def test_outfits_follow_the_fitted_pose(self):
        for state, index, outfit in (("jump", 0, "beret"), ("drag", 1, "scarf_blue"),
                                     ("sleep", 2, "cardigan")):
            with self.subTest(state=state, outfit=outfit):
                meta = self.pet._animation_meta(state)
                source = meta["frames"][index]
                scale, dx, dy = meta["fit"][index]
                self.assertIsNotNone(wardrobe_presets._curated_frame(source, outfit))
                self.pet.wardrobe_choice = "original"
                plain = self.pet._frame_pm(index, state, False)
                self.pet.wardrobe_choice = outfit
                dressed = self.pet._frame_pm(index, state, False)
                raw_x, raw_y, raw_n = changed_centroid(source, wardrobe_presets.decorate_preset(source, outfit))
                fit_x, fit_y, fit_n = changed_centroid(plain, dressed)
                self.assertAlmostEqual(fit_x, scale * raw_x + dx, delta=1.5)
                self.assertAlmostEqual(fit_y, scale * raw_y + dy, delta=1.5)
                self.assertGreater(fit_n, raw_n * scale * scale * .8)

    def played(self, state):
        meta = self.pet._animation_meta(state)
        return [silhouette(self.pet._frame_pm(i, state, False)) for i in range(len(meta["frames"]))]

    def test_kicks_are_not_mistaken_for_a_body_shift(self):
        # Celebrate kicks a foot out while the face stays put; centring on the
        # feet once slid frames 2 and 7 four pixels left.
        for state in ("celebrate", "wave", "sleep", "jump", "idle"):
            frames = self.played(state)
            for key in ("cx", "cx_low"):
                values = sorted(f[key] for f in frames)
                middle = values[len(values) // 2]
                with self.subTest(state=state, centre=key):
                    self.assertLessEqual(max(abs(v - middle) for v in values), 3.0, values)

    def test_lying_sleep_keeps_one_height_and_size(self):
        # Frames 1, 3, 5 are a taller curled pose; playing them made the body
        # pump between 142 and 168 px every second.
        frames = self.played("liesleep")
        for key in ("height", "area"):
            values = [f[key] ** (0.5 if key == "area" else 1) for f in frames]
            middle = sorted(values)[len(values) // 2]
            with self.subTest(measure=key):
                self.assertLessEqual(max(abs(v / middle - 1) for v in values), .04, values)
        self.assertEqual(self.bank.states["liesleep"]["playback"]["source_indices"][0], 0)

    def test_reversed_bridges_carry_reversed_fits(self):
        self.assertEqual(self.bank.states["wake_bridge"]["fit"],
                         list(reversed(self.bank.states["sleep_bridge"]["fit"])))

    def test_calm_idle_holds_one_pose_with_short_blinks(self):
        playback = self.bank.states["idle"]["playback"]
        sources, durations = playback["source_indices"], playback["durations"]
        self.assertEqual(sources, tuple(i for i, _ in IDLE_PLAYBACK))
        self.assertEqual(sources[0], 0)
        self.assertTrue(playback["loop"])
        total = sum(durations)
        self.assertGreaterEqual(total, 12000)
        held = sum(ms for i, ms in zip(sources, durations) if i == 0)
        self.assertGreaterEqual(held / total, .9)
        for source, ms in zip(sources, durations):
            if source == 2:            # the ^^ frame reads as a blink only when short
                self.assertLessEqual(ms, 150)
        # The wardrobe preview sizes its "n / n" counter for one-digit counts.
        self.assertLessEqual(len(sources), 9)

    def test_imported_packs_get_no_packaged_fit(self):
        with tempfile.TemporaryDirectory() as temporary:
            for name in ("sprite-sheet-alpha.png", "manifest.json"):
                shutil.copy(ASSETS / name, Path(temporary) / name)
            bank = SpriteBank(Path(temporary))
        self.assertFalse(any("fit" in meta for meta in bank.states.values()))

    def test_malformed_fit_rows_are_ignored(self):
        bank = SpriteBank.__new__(SpriteBank)
        frame = QPixmap(4, 4)
        bank.states = {"idle": {"frames": [frame, frame], "durations": [100, 100], "loop": True}}
        for table in ({"idle": [[0.9, 0, 0]]}, {"idle": [[0.9, 0, 0], [9, 0, 0]]},
                      {"idle": [[0.9, 0, 0], [1, float("nan"), 0]]}, {"idle": "x"}, ["idle"]):
            bank._frame_fit = table
            bank._apply_frame_fits()
            self.assertNotIn("fit", bank.states["idle"], table)


class HandOverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.pet = PetWidget(FakeBank(), display_size=32)
        self.pet.tick.stop()
        self.pet.motion_amp = 1

    def tearDown(self):
        self.pet.close()
        self.app.processEvents()

    def tick(self, ms):
        while ms > 0:
            step = min(ms, 50)
            with patch("pet.time.monotonic", return_value=self.pet._last_tick + step / 1000):
                self.pet._on_tick()
            ms -= step

    def enter(self, state, elapsed):
        """Enter a state, let its own hand-over finish, then sit at a known phase."""
        self.pet.set_state(state)
        self.tick(self.pet.FX_BLEND_MS + 50)
        self.assertIsNone(self.pet._fx_from)
        self.pet.frame_idx, self.pet._frame_elapsed = 0, elapsed

    def test_stopping_a_walk_eases_its_sway_out_instead_of_snapping(self):
        self.enter("walk", 25)                # phase 1/8: sway at its peak
        swaying = self.pet._proc_fx()
        self.assertGreater(abs(swaying[2]), 1)
        self.pet.set_state("idle")
        self.assertAlmostEqual(self.pet._proc_fx()[2], swaying[2])
        self.tick(self.pet.FX_BLEND_MS / 2)
        self.assertLess(abs(self.pet._proc_fx()[2]), abs(swaying[2]))
        self.assertGreater(abs(self.pet._proc_fx()[2]), 0)
        self.tick(self.pet.FX_BLEND_MS)
        self.assertIsNone(self.pet._fx_from)
        self.assertEqual(self.pet._proc_fx()[2], 0)

    def test_hand_over_mask_covers_the_fading_sway(self):
        self.pet.motion_amp = 2
        self.enter("dance", 50)               # phase 1/4: lean at its peak
        self.pet.set_state("idle")
        self.pet._update_mask()
        sx, sy, angle, dx, dy = self.pet._proc_fx()
        self.assertGreater(abs(angle), 5)
        image = QImage(self.pet.width(), self.pet.height(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rx, ry, rw, rh = self.pet._sprite_draw_rect()
        painter.translate(rx + rw / 2 + dx, ry + rh + dy)
        painter.rotate(angle)
        painter.scale(sx, sy)
        painter.translate(-rx - rw / 2, -ry - rh)
        self.pet._draw_scaled(painter, self.pet._cur_scaled_pm())
        painter.end()
        region = self.pet.mask()
        for y in range(image.height()):
            for x in range(image.width()):
                if image.pixelColor(x, y).alpha() > 128:
                    self.assertTrue(region.contains(QPoint(x, y)), (x, y))

    def test_reduced_motion_and_still_get_no_hand_over(self):
        self.pet.set_state("walk")
        self.pet._frame_elapsed = 25
        self.pet.set_state("still")
        self.assertIsNone(self.pet._fx_from)
        self.assertEqual(self.pet._proc_fx(), (1.0, 1.0, 0.0, 0.0, 0.0))
        self.pet.set_state("walk")
        self.pet._frame_elapsed = 25
        self.pet.set_state("idle")
        self.assertIsNotNone(self.pet._fx_from)
        self.pet.set_reduced_motion(True)
        self.assertIsNone(self.pet._fx_from)
        self.assertEqual(self.pet._proc_fx(), (1.0, 1.0, 0.0, 0.0, 0.0))
        self.pet.set_state("walk")
        self.assertIsNone(self.pet._fx_from)
        self.pet.play_transition("walk_start")
        self.assertIsNone(self.pet._transition_kind)

    def test_transitions_use_their_own_eased_lengths(self):
        for kind, length in TRANSITION_MS.items():
            self.pet.play_transition(kind)
            self.assertEqual(self.pet._transition_duration, length)
        self.pet.play_transition("landing", 90)
        self.assertEqual(self.pet._transition_duration, 90)


class TransitionShapeTests(unittest.TestCase):
    def test_envelopes_start_and_end_at_rest_without_steps(self):
        for kind in TRANSITION_MS:
            with self.subTest(kind=kind):
                samples = [transition_envelope(kind, i / 300) for i in range(301)]
                self.assertAlmostEqual(samples[0], 0, places=6)
                self.assertAlmostEqual(samples[-1], 0, places=6)
                self.assertAlmostEqual(max(samples), 1, delta=.01)
                self.assertLess(max(abs(b - a) for a, b in zip(samples, samples[1:])), .03)
        landing = [transition_envelope("landing", i / 100) for i in range(101)]
        self.assertLessEqual(landing.index(max(landing)), 35)

    def test_default_amplitude_stays_small(self):
        for kind, length in TRANSITION_MS.items():
            for elapsed in range(0, int(length) + 1, 5):
                sx, sy, rot, dx, dy = compute_proc_fx("wave", .8, False, False, 0, kind, elapsed, length)
                self.assertLessEqual(abs(sx - 1), .025, kind)
                self.assertLessEqual(abs(sy - 1), .03, kind)
                self.assertLessEqual(abs(rot), .85, kind)

    def test_breath_is_slow_and_shared_by_resting_states(self):
        with patch("syeonpet.pet.sprite_bank.time.monotonic", return_value=math.pi / 3):
            idle = compute_proc_fx("idle", 1, False, False, 0, None, 0, 1)
            sleep = compute_proc_fx("sleep", 1, False, False, 0, None, 0, 1)
        self.assertAlmostEqual(idle[1], 1 + .012 * math.sin(math.pi / 3 * 1.5))
        self.assertAlmostEqual(sleep[1], 1 + .012 * math.sin(math.pi / 3 * 1.2))
        self.assertEqual(compute_proc_fx("idle", 1, True, False, 0, None, 0, 1), (1.0, 1.0, 0.0, 0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
