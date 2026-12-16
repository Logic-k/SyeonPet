"""션이 바탕화면을 살피고 파일을 나르는 순서 — 가짜 애완동물로만 검사한다."""
from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from syeonpet.tidy import core
from syeonpet.tidy.agent import CARRY_TIMEOUT, PUTIN_TIMEOUT, WARMUP_SECONDS, TidyAgent
from syeonpet.tidy.window import TidyWindow


def touch(path: Path, age_minutes: float = 60) -> Path:
    path.write_text("내용", encoding="utf-8")
    stamp = time.time() - age_minutes * 60
    os.utime(path, (stamp, stamp))
    return path


class FakePet:
    def __init__(self):
        self.state = "idle"
        self._dragging = False
        self._finished = False
        self.visible = True

    def isVisible(self):
        return self.visible

    def one_shot_finished(self):
        return self._finished


class FakeBehavior:
    def __init__(self, pet: FakePet):
        self.pet = pet
        self.mode = "idle"
        self.onboarding_active = False
        self._fell = False
        self.sleeping = False
        self.fully_asleep = False
        self.animate = True
        self.played: list[str] = []

    def play_extra_motion(self, state: str) -> bool:
        if not self.animate:
            return False
        self.played.append(state)
        self.pet.state = state
        self.pet._finished = False
        self.mode = "oneshot:idle"
        return True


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
        self.results = []
        self.agent = TidyAgent(
            self.pet, self.behavior, self.bubble,
            config={"folder_name": "션 정리함"}, settings=self.settings, desktop=self.desktop,
            clock=lambda: self.now[0], wall_clock=lambda: self.wall[0])
        self.agent.finished.connect(self.results.append)

    def tearDown(self):
        self.agent.stop_watch()
        self.agent._timer.stop()
        self.app.processEvents()
        self.temporary.cleanup()

    def _finish_animation(self) -> None:
        self.now[0] += CARRY_TIMEOUT + 1
        self.agent._poll()
        self.now[0] += PUTIN_TIMEOUT + 1
        self.agent._poll()

    def test_manual_run_carries_files_then_puts_them_in(self):
        touch(self.desktop / "보고서.docx")
        touch(self.desktop / "사진.png")
        self.assertTrue(self.agent.start_manual())
        self.agent._timer.stop()
        self.assertEqual(self.behavior.played, ["carry"])
        self.assertEqual(self.pet.state, "carry")
        self.agent._poll()
        self.assertEqual(self.behavior.played, ["carry"])
        self.now[0] += CARRY_TIMEOUT + 1
        self.agent._poll()
        self.assertEqual(self.behavior.played, ["carry", "putin"])
        self.assertTrue((self.desktop / "션 정리함" / "문서" / "보고서.docx").is_file())
        self.assertTrue((self.desktop / "션 정리함" / "사진" / "사진.png").is_file())
        self.now[0] += PUTIN_TIMEOUT + 1
        self.agent._poll()
        self.assertFalse(self.agent.running)
        self.assertEqual(len(self.results), 1)
        self.assertEqual((self.results[0].moved, self.results[0].failed), (2, 0))
        self.assertIsNotNone(self.results[0].journal)

    def test_progress_waits_for_the_carry_gesture_to_end(self):
        touch(self.desktop / "보고서.docx")
        self.agent.start_manual()
        self.agent._timer.stop()
        self.now[0] += 1.0
        self.pet._finished = True
        self.agent._poll()
        self.assertEqual(self.behavior.played, ["carry", "putin"])

    def test_quiet_run_skips_the_gestures_but_still_moves_files(self):
        touch(self.desktop / "보고서.docx")
        self.behavior.animate = False
        self.assertTrue(self.agent.start_manual())
        self.agent._timer.stop()
        self.assertEqual(self.behavior.played, [])
        self.agent._poll()
        self.assertFalse(self.agent.running)
        self.assertEqual(self.behavior.played, [])
        self.assertTrue((self.desktop / "션 정리함" / "문서" / "보고서.docx").is_file())
        self.assertEqual(self.results[0].moved, 1)

    def test_undo_returns_the_last_run(self):
        touch(self.desktop / "보고서.docx")
        self.behavior.animate = False
        self.agent.start_manual()
        self.agent._timer.stop()
        self.agent._poll()
        self.assertFalse((self.desktop / "보고서.docx").exists())
        result = self.agent.undo()
        self.assertEqual(result.restored, 1)
        self.assertTrue((self.desktop / "보고서.docx").is_file())
        self.assertIsNone(self.agent.latest_journal())

    def test_cancel_stops_before_files_move(self):
        touch(self.desktop / "보고서.docx")
        self.agent.start_manual()
        self.agent._timer.stop()
        self.agent.cancel()
        self.assertFalse(self.agent.running)
        self.assertTrue((self.desktop / "보고서.docx").is_file())
        self.assertTrue(self.results[0].cancelled)
        self.assertEqual(self.results[0].moved, 0)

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
        self.assertEqual(self.behavior.played, ["carry"])
        self._finish_animation()
        self.assertEqual(self.results[0].moved, 2)
        self.assertEqual(float(self.settings.value("last_auto_epoch", 0.0)), 10 ** 9)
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
        self.agent = TidyAgent(FakePet(), FakeBehavior(FakePet()), FakeBubble(),
                               config={}, settings=settings, desktop=self.desktop)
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
