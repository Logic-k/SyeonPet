"""션이 바탕화면을 살피고 파일을 아이콘에서 아이콘으로 하나씩 나르는 순서."""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRect, QSettings
from PySide6.QtWidgets import QApplication

from behavior import BehaviorController
from pet import ASSETS, PetWidget, SpriteBank
from syeonpet.tidy import core
from syeonpet.tidy.agent import (CARRY_TIMEOUT, PUTIN_TIMEOUT, WARMUP_SECONDS,
                                 TidyAgent, _qt_screens)
from syeonpet.tidy.icons import IconSpot
from syeonpet.tidy.window import TidyWindow


def touch(path: Path, age_minutes: float = 60) -> Path:
    path.write_text("내용", encoding="utf-8")
    stamp = time.time() - age_minutes * 60
    os.utime(path, (stamp, stamp))
    return path


class FakePet:
    """300x168 pet window; the visible sprite bottom-centre is the feet anchor."""

    def __init__(self, x: int = 500, y: int = 700):
        self.state = "idle"
        self._dragging = False
        self._finished = False
        self.visible = True
        self.reduced_motion = False
        self.facing_left = False
        self._x, self._y = x, y
        self.trail: list[tuple[int, int]] = []

    def isVisible(self):
        return self.visible

    def one_shot_finished(self):
        return self._finished

    def x(self):
        return self._x

    def y(self):
        return self._y

    def width(self):
        return 300

    def height(self):
        return 168

    def move(self, x, y):
        self._x, self._y = int(x), int(y)
        self.trail.append((self._x, self._y))

    def sprite_rect_global(self):
        return QRect(self._x + 66, self._y, 168, 168)

    def feet(self):
        return (self._x + 150, self._y + 168)


class FakeBehavior:
    def __init__(self, pet: FakePet):
        self.pet = pet
        self.mode = "idle"
        self.onboarding_active = False
        self._fell = False
        self.sleeping = False
        self.fully_asleep = False
        self.can_tidy = True
        self.states = {"carry", "carry_walk", "putin", "walk"}
        self.shown: list[str] = []
        self.attempted: list[str] = []

    def begin_tidy(self):
        if not self.can_tidy:
            return False
        if self.mode == "tidy":
            return True
        self.mode = "tidy"
        return True

    def show_tidy_state(self, state):
        self.attempted.append(state)
        if self.mode != "tidy" or state not in self.states:
            return False
        if self.pet.state != state:
            self.pet.state = state
            self.pet._finished = False
            self.shown.append(state)
        return True

    def end_tidy(self):
        if self.mode == "tidy":
            self.mode = "idle"
            self.pet.state = "idle"


class FakeLocator:
    def __init__(self, points=None):
        self.points_map = dict(points or {})
        self.calls = 0

    def points(self):
        self.calls += 1
        return dict(self.points_map)


class FakeBubble:
    def __init__(self):
        self.hidden = True

    def isHidden(self):
        return self.hidden


class TidyAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        base = Path(self.temporary.name)
        self.desktop = base / "desktop"
        self.desktop.mkdir()
        self.settings = QSettings(str(base / "tidy.ini"), QSettings.Format.IniFormat)
        self.settings.setFallbacksEnabled(False)
        self.pet = FakePet()
        self.behavior = FakeBehavior(self.pet)
        self.bubble = FakeBubble()
        self.now = [1000.0]
        self.wall = [100000.0]
        self.locator = FakeLocator()
        self.results = []
        self.agent = self._make_agent()

    def _make_agent(self):
        agent = TidyAgent(
            self.pet, self.behavior, self.bubble,
            config={"folder_name": "션 정리함"}, settings=self.settings,
            desktop=self.desktop, clock=lambda: self.now[0],
            wall_clock=lambda: self.wall[0], locator=self.locator)
        agent.finished.connect(self.results.append)
        return agent

    def tearDown(self):
        self.agent.stop_watch()
        self.agent._timer.stop()
        self.app.processEvents()
        self.temporary.cleanup()

    def _start(self):
        self.assertTrue(self.agent.start_manual())
        self.agent._timer.stop()

    def _advance(self, seconds: float, step: float = 0.05):
        remaining = seconds
        while remaining > 1e-9:
            delta = min(step, remaining)
            self.now[0] += delta
            remaining -= delta
            self.agent._poll()

    def _run_until(self, phase: str, limit: float = 30.0):
        spent = 0.0
        while self.agent._phase != phase and spent < limit:
            self.now[0] += 0.05
            spent += 0.05
            self.agent._poll()
        self.assertEqual(self.agent._phase, phase, f"never reached {phase}")

    def _finish_gesture(self):
        self.pet._finished = True
        self.now[0] += 0.01
        self.agent._poll()

    def _drain(self, limit: int = 400):
        for _ in range(limit):
            if not self.agent.running:
                return
            self.pet._finished = True
            self.now[0] += 0.05
            self.agent._poll()
        self.fail("tidy run did not finish")

    def test_manual_run_walks_file_by_file_from_icon_to_icon(self):
        touch(self.desktop / "보고서.docx")
        touch(self.desktop / "사진.png")
        self.locator.points_map = {"보고서": (200, 300), "사진.png": (400, 500), "션 정리함": (900, 200)}
        self._start()
        self.assertEqual(self.behavior.mode, "tidy")
        self.assertEqual(self.pet.state, "carry_walk")
        self.assertTrue(self.pet.facing_left)  # first icon is left of the pet
        # The folder exists right away so its icon can be walked to.
        self.assertTrue((self.desktop / "션 정리함").is_dir())

        self._run_until("pickup")
        self.assertEqual(self.pet.feet(), (200, 300))
        self.assertEqual(self.pet.state, "carry")
        self.assertEqual(self.behavior.shown, ["carry_walk", "carry"])
        self._finish_gesture()
        self.assertTrue((self.desktop / "션 정리함" / "문서" / "보고서.docx").is_file())
        self.assertTrue((self.desktop / "사진.png").is_file())  # one file at a time
        self.assertEqual(self.agent._phase, "to_folder")
        self.assertEqual(self.pet.state, "carry_walk")
        self.assertFalse(self.pet.facing_left)  # the folder icon is to the right

        self._run_until("putin")
        self.assertEqual(self.pet.feet(), (900, 200))
        self.assertEqual(self.pet.state, "putin")
        self._finish_gesture()
        self.assertEqual(self.agent._phase, "to_source")
        self.assertTrue(self.pet.facing_left)  # the second icon is to the left

        self._run_until("pickup")
        self.assertEqual(self.pet.feet(), (400, 500))
        self.assertEqual(self.pet.state, "carry")
        self._finish_gesture()
        self.assertTrue((self.desktop / "션 정리함" / "사진" / "사진.png").is_file())
        self._run_until("putin")
        self.assertEqual(self.pet.feet(), (900, 200))
        self._finish_gesture()
        self.assertEqual(self.pet.state, "walk")  # walking home without a file
        self._run_until("return")
        self._drain()
        self.assertEqual((self.pet.x(), self.pet.y()), (500, 700))
        self.assertEqual(self.behavior.mode, "idle")
        self.assertEqual(self.pet.state, "idle")
        self.assertFalse(self.agent.running)
        self.assertEqual(len(self.results), 1)
        self.assertEqual((self.results[0].moved, self.results[0].failed), (2, 0))
        self.assertIsNotNone(self.results[0].journal)
        self.assertEqual(self.behavior.shown, [
            "carry_walk", "carry", "carry_walk", "putin",
            "carry_walk", "carry", "carry_walk", "putin", "walk"])
        # The walk is animated in small steps, never a jump.
        self.assertGreater(len(self.pet.trail), 20)

    def test_each_file_icon_is_read_again_so_moved_icons_are_found(self):
        touch(self.desktop / "보고서.docx")
        touch(self.desktop / "사진.png")
        self.locator.points_map = {"보고서": (200, 300), "사진.png": (400, 500), "션 정리함": (900, 200)}
        self._start()
        self._run_until("pickup")
        self._finish_gesture()
        self._run_until("putin")
        # Once the first icon disappears the remaining icons are laid out again.
        self.locator.points_map["사진.png"] = (420, 520)
        self._finish_gesture()
        self._run_until("pickup")
        self.assertEqual(self.pet.feet(), (420, 520))

    def test_quiet_run_skips_the_trip_and_keeps_the_pet_put(self):
        touch(self.desktop / "보고서.docx")
        self.locator.points_map = {"보고서": (200, 300), "션 정리함": (900, 200)}
        self.behavior.can_tidy = False
        self._start()
        self.assertFalse(self.behavior.mode == "tidy")
        self.agent._poll()
        self.assertFalse(self.agent.running)
        self.assertEqual(self.behavior.shown, [])
        self.assertEqual((self.pet.x(), self.pet.y()), (500, 700))
        self.assertTrue((self.desktop / "션 정리함" / "문서" / "보고서.docx").is_file())
        self.assertEqual(self.results[0].moved, 1)

    def test_unknown_icon_positions_tidy_in_place_with_gestures(self):
        touch(self.desktop / "보고서.docx")
        touch(self.desktop / "사진.png")
        self._start()
        self._drain()
        self.assertEqual((self.pet.x(), self.pet.y()), (500, 700))
        self.assertEqual(self.behavior.shown, ["carry", "putin", "carry", "putin"])
        self.assertTrue((self.desktop / "션 정리함" / "문서" / "보고서.docx").is_file())
        self.assertEqual(self.results[0].moved, 2)

    def test_missing_sprites_skip_the_gesture_but_still_walk(self):
        touch(self.desktop / "보고서.docx")
        self.locator.points_map = {"보고서": (200, 300), "션 정리함": (900, 200)}
        self.behavior.states = {"walk"}
        self._start()
        self.assertEqual(self.pet.state, "walk")
        self._drain()
        self.assertTrue((self.desktop / "션 정리함" / "문서" / "보고서.docx").is_file())
        self.assertEqual((self.pet.x(), self.pet.y()), (500, 700))
        self.assertIn("carry", self.behavior.attempted)
        self.assertNotIn("carry", self.behavior.shown)

    def test_missing_file_is_skipped_before_walking_to_its_icon(self):
        touch(self.desktop / "보고서.docx")
        touch(self.desktop / "사진.png")
        plan = core.build_plan(self.desktop, self.agent.rules)
        self.assertEqual(plan.move_count, 2)
        (self.desktop / "보고서.docx").unlink()
        self.locator.points_map = {"보고서": (200, 300), "사진.png": (400, 500), "션 정리함": (900, 200)}
        self.assertTrue(self.agent.start_plan(plan))
        self.agent._timer.stop()
        self._run_until("pickup")
        self.assertEqual(self.pet.feet(), (400, 500))
        self._finish_gesture()
        self._drain()
        self.assertEqual((self.results[0].moved, self.results[0].failed), (1, 0))

    def test_cancel_mid_trip_returns_the_pet_home(self):
        touch(self.desktop / "보고서.docx")
        touch(self.desktop / "사진.png")
        self.locator.points_map = {"보고서": (200, 300), "사진.png": (400, 500), "션 정리함": (900, 200)}
        self._start()
        self._run_until("pickup")
        self._finish_gesture()
        self._run_until("putin")
        self.pet._finished = True
        self.now[0] += 0.01
        self.agent._poll()
        self.now[0] += 0.1
        self.agent._poll()  # somewhere between the folder and the second icon
        self.agent.cancel()
        self.assertFalse(self.agent.running)
        self.assertEqual((self.pet.x(), self.pet.y()), (500, 700))
        self.assertEqual(self.behavior.mode, "idle")
        self.assertEqual(self.pet.state, "idle")
        self.assertEqual(self.results[0].moved, 1)
        self.assertTrue(self.results[0].cancelled)
        self.assertTrue((self.desktop / "사진.png").is_file())

    def test_shutdown_mid_trip_journals_moved_files_without_signals(self):
        touch(self.desktop / "보고서.docx")
        touch(self.desktop / "사진.png")
        self.locator.points_map = {"보고서": (200, 300), "사진.png": (400, 500), "션 정리함": (900, 200)}
        self._start()
        self._run_until("pickup")
        self._finish_gesture()
        self.agent.shutdown()
        self.assertFalse(self.agent.running)
        self.assertEqual(self.results, [])  # nothing is spoken while quitting
        journal = core.latest_journal(self.desktop / "션 정리함")
        self.assertIsNotNone(journal)
        self.assertEqual(len(json.loads(journal.read_text(encoding="utf-8"))["moves"]), 1)
        self.assertTrue((self.desktop / "사진.png").is_file())

    def test_taking_the_pet_back_mid_trip_stops_quietly(self):
        touch(self.desktop / "보고서.docx")
        self.locator.points_map = {"보고서": (200, 300), "션 정리함": (900, 200)}
        self._start()
        self.now[0] += 0.15
        self.agent._poll()
        moved_to = (self.pet.x(), self.pet.y())
        self.assertNotEqual(moved_to, (500, 700))
        self.behavior.mode = "drag"  # the user picked her up
        self.now[0] += 0.02
        self.agent._poll()
        self.assertFalse(self.agent.running)
        self.assertEqual((self.pet.x(), self.pet.y()), moved_to)
        self.assertEqual(self.behavior.mode, "drag")
        self.assertTrue(self.results[0].cancelled)
        self.assertEqual(self.results[0].moved, 0)
        self.assertTrue((self.desktop / "보고서.docx").is_file())

    def test_gesture_timeout_moves_on_when_the_animation_stalls(self):
        touch(self.desktop / "보고서.docx")
        self._start()
        self.assertEqual(self.pet.state, "carry")
        self.now[0] += CARRY_TIMEOUT + 0.01
        self.agent._poll()
        self.assertTrue((self.desktop / "션 정리함" / "문서" / "보고서.docx").is_file())
        self.assertEqual(self.pet.state, "putin")
        self.now[0] += PUTIN_TIMEOUT + 0.01
        self.agent._poll()
        self.assertFalse(self.agent.running)

    def test_undo_returns_the_last_run(self):
        touch(self.desktop / "보고서.docx")
        self.behavior.can_tidy = False
        self._start()
        self.agent._poll()
        self.assertFalse((self.desktop / "보고서.docx").exists())
        result = self.agent.undo()
        self.assertEqual(result.restored, 1)
        self.assertTrue((self.desktop / "보고서.docx").is_file())
        self.assertIsNone(self.agent.latest_journal())

    def test_auto_waits_for_warmup_and_refuses_a_tidy_desktop(self):
        for index in range(3):
            touch(self.desktop / f"파일{index}.txt")
        self.agent.update_rules(clutter_threshold=3, auto_every_minutes=10,
                                max_auto_files=2, auto_min_age_minutes=5)
        self.now[0] += WARMUP_SECONDS - 1
        self.assertFalse(self.agent.maybe_auto())
        self.now[0] += 2
        self.wall[0] = 10 ** 9
        self.assertTrue(self.agent.maybe_auto())
        self.agent._timer.stop()
        self.assertEqual(self.behavior.mode, "tidy")
        self.assertEqual(self.pet.state, "carry")
        self._drain()
        self.assertEqual(self.results[0].moved, 2)
        self.assertEqual(float(self.settings.value("last_auto_epoch", 0.0)), 10 ** 9)
        self.assertEqual(self.behavior.mode, "idle")
        self.assertFalse(self.agent.maybe_auto())

    def test_auto_stays_quiet_below_the_threshold(self):
        for index in range(2):
            touch(self.desktop / f"파일{index}.txt")
        self.agent.update_rules(clutter_threshold=3)
        self.now[0] += WARMUP_SECONDS + 1
        self.assertFalse(self.agent.maybe_auto())
        self.assertFalse(self.agent.running)
        self.assertEqual(self.settings.value("last_auto_epoch", None), None)

    def test_auto_skips_a_pet_that_is_busy(self):
        for index in range(3):
            touch(self.desktop / f"파일{index}.txt")
        self.agent.update_rules(clutter_threshold=3)
        self.now[0] += WARMUP_SECONDS + 1
        self.behavior.mode = "thinking"
        self.assertFalse(self.agent.maybe_auto())
        self.behavior.mode = "idle"
        self.agent._next_check = 0.0
        self.bubble.hidden = False
        self.assertFalse(self.agent.maybe_auto())
        self.agent._next_check = 0.0
        self.bubble.hidden = True
        self.assertTrue(self.agent.maybe_auto())
        self.agent._timer.stop()

    def test_rules_persist_through_settings(self):
        self.agent.update_rules(folder_name="내 정리함", auto_enabled=False,
                                exclude_names=["급한.docx"])
        fresh = TidyAgent(self.pet, self.behavior, self.bubble, config={},
                          settings=self.settings, desktop=self.desktop)
        self.assertEqual(fresh.rules.folder_name, "내 정리함")
        self.assertFalse(fresh.rules.auto_enabled)
        self.assertEqual(fresh.rules.exclude_names, ("급한.docx",))


class RealPetTripTests(unittest.TestCase):
    """The real sprite bank, pet and BehaviorController on a temporary desktop."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        base = Path(self.temporary.name)
        self.desktop = base / "desktop"
        self.desktop.mkdir()
        settings = QSettings(str(base / "tidy.ini"), QSettings.Format.IniFormat)
        settings.setFallbacksEnabled(False)
        self.pet = PetWidget(SpriteBank(ASSETS), display_size=64, wardrobe_settings=settings)
        self.behavior = BehaviorController(self.pet)
        self.pet.tick.stop()
        self.behavior.timer.stop()
        self.now = [1000.0]
        self.results = []
        self.locator = FakeLocator()
        self.agent = TidyAgent(self.pet, self.behavior, FakeBubble(), config={},
                               settings=settings, desktop=self.desktop,
                               clock=lambda: self.now[0], wall_clock=lambda: 10 ** 9,
                               locator=self.locator)
        self.agent.finished.connect(self.results.append)

    def tearDown(self):
        self.agent._timer.stop()
        self.agent.stop_watch()
        self.pet.close()
        self.app.processEvents()
        self.temporary.cleanup()

    def _drain(self, limit: int = 600):
        for _ in range(limit):
            if not self.agent.running:
                return
            self.pet._advance_frame(2000)  # finish one-shot gestures at once
            self.behavior._tick()
            self.now[0] += 0.05
            self.agent._poll()
        self.fail("tidy run did not finish")

    def test_real_pet_carries_each_file_and_returns_to_idle(self):
        touch(self.desktop / "보고서.docx")
        touch(self.desktop / "사진.png")
        self.locator.points_map = {"보고서": (160, 220), "사진.png": (320, 360), "션 정리함": (700, 160)}
        origin = self.pet.pos()
        self.assertTrue(self.agent.start_manual())
        self.agent._timer.stop()
        self.assertEqual(self.behavior.mode, "tidy")
        self.assertEqual(self.pet.state, "carry_walk")
        self.assertEqual(self.pet.sprites.states["carry_walk"]["loop"], True)
        self.behavior._tick()
        self.assertEqual((self.behavior.mode, self.pet.state), ("tidy", "carry_walk"))
        self.assertFalse(self.behavior.play_extra_motion("carry"))

        for _ in range(2000):
            self.pet._advance_frame(2000)
            self.behavior._tick()
            self.now[0] += 0.05
            self.agent._poll()
            if not self.agent.running:
                break
        self.assertFalse(self.agent.running)
        self.assertEqual(len(self.results), 1)
        self.assertEqual((self.results[0].moved, self.results[0].failed), (2, 0))
        self.assertTrue((self.desktop / "션 정리함" / "문서" / "보고서.docx").is_file())
        self.assertTrue((self.desktop / "션 정리함" / "사진" / "사진.png").is_file())
        # The pet is home; the behavior settles its turn-home transition to idle.
        self.assertEqual(self.pet.pos(), origin)
        self.pet._advance_frame(2000)
        self.behavior._tick()
        self.assertEqual((self.behavior.mode, self.pet.state), ("idle", "idle"))
        self.assertTrue(self.behavior.can_play_extra_motion("carry"))


class DesktopIconMapTests(unittest.TestCase):
    def test_spots_are_mapped_through_physical_monitors(self):
        from syeonpet.tidy.agent import DesktopIconMap
        spot = IconSpot("보고서.docx", 164, 6, 324, 210)
        mapper = DesktopIconMap(
            reader=lambda: [spot],
            monitors=lambda: [("\\\\.\\DISPLAY1", 0, 0, 2880, 1800)],
            screens=lambda: [("\\\\.\\DISPLAY1", 0, 0, 1440, 900)])
        self.assertEqual(mapper.points(), {"보고서.docx": (122, 151)})

    def test_unreadable_desktop_yields_no_points(self):
        from syeonpet.tidy.agent import DesktopIconMap

        def fail():
            raise OSError("no shell")

        self.assertEqual(DesktopIconMap(reader=fail).points(), {})
        self.assertEqual(DesktopIconMap(reader=lambda: []).points(), {})

    def test_qt_screens_report_logical_geometry(self):
        screens = _qt_screens()
        self.assertTrue(screens)
        for name, x, y, width, height in screens:
            self.assertIsInstance(name, str)
            self.assertGreater(width, 0)
            self.assertGreater(height, 0)


class TidyWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        base = Path(self.temporary.name)
        self.desktop = base / "desktop"
        self.desktop.mkdir()
        touch(self.desktop / "보고서.docx")
        touch(self.desktop / "사진.png")
        settings = QSettings(str(base / "tidy.ini"), QSettings.Format.IniFormat)
        settings.setFallbacksEnabled(False)
        pet = FakePet()
        self.agent = TidyAgent(pet, FakeBehavior(pet), FakeBubble(),
                               config={}, settings=settings, desktop=self.desktop,
                               locator=FakeLocator())
        self.window = TidyWindow(self.agent)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.temporary.cleanup()

    def test_preview_lists_the_planned_files(self):
        self.window.refresh()
        self.assertEqual(self.window.list.count(), 2)
        self.assertTrue(self.window.start_button.isEnabled())
        self.assertFalse(self.window.undo_button.isEnabled())
        self.assertIn("옮길 파일 2개", self.window.summary.text())

    def test_keep_selected_adds_an_exclusion(self):
        self.window.refresh()
        self.window.list.item(0).setSelected(True)
        self.window._keep_selected()
        self.assertEqual(len(self.agent.rules.exclude_names), 1)
        self.window.refresh()
        self.assertEqual(self.window.list.count(), 1)

    def test_missing_desktop_disables_the_run(self):
        self.agent._desktop = self.desktop / "없는 폴더"
        self.window.refresh()
        self.assertFalse(self.window.start_button.isEnabled())
        self.assertIn("찾지 못했어요", self.window.summary.text())


if __name__ == "__main__":
    unittest.main()
