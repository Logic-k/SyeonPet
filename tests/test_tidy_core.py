"""바탕화면 정리 규칙, 미리보기, 이동과 되돌리기 — 임시 바탕화면에서만 검사한다."""
from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from syeonpet.tidy import core


def touch(path: Path, text: str = "내용", age_minutes: float = 60) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    stamp = time.time() - age_minutes * 60
    os.utime(path, (stamp, stamp))
    return path


class TidyRulesTests(unittest.TestCase):
    def test_folder_name_is_always_one_safe_name(self):
        self.assertEqual(core.safe_folder_name("  내/정리*함  "), "내정리함")
        self.assertEqual(core.safe_folder_name(".."), core.DEFAULT_FOLDER_NAME)
        self.assertEqual(core.safe_folder_name("desktop.ini"), core.DEFAULT_FOLDER_NAME)
        self.assertEqual(core.safe_folder_name("CON"), core.DEFAULT_FOLDER_NAME)
        self.assertEqual(core.safe_folder_name("nul.txt"), core.DEFAULT_FOLDER_NAME)
        self.assertEqual(core.safe_folder_name(""), core.DEFAULT_FOLDER_NAME)
        self.assertLessEqual(len(core.safe_folder_name("가" * 100)), 60)

    def test_invalid_values_fall_back_and_extensions_normalize(self):
        rules = core.TidyRules.from_dict({
            "clutter_threshold": "많이", "auto_every_minutes": 1,
            "auto_enabled": "no", "max_auto_files": 0,
            "exclude_extensions": ["TXT", ".png", "txt"],
        })
        self.assertFalse(rules.auto_enabled)
        self.assertEqual(rules.clutter_threshold, 12)
        self.assertEqual(rules.auto_every_minutes, 10)
        self.assertEqual(rules.max_auto_files, 1)
        self.assertEqual(rules.exclude_extensions, (".txt", ".png"))

    def test_rules_round_trip_through_their_stored_form(self):
        rules = core.TidyRules(folder_name="정리 함", exclude_names=("급한 메모.docx",),
                               organize_by_kind=False, keep_recent_days=3)
        self.assertEqual(core.TidyRules.from_dict(rules.to_dict()), rules.normalized())

    def test_unknown_stored_keys_are_ignored(self):
        rules = core.TidyRules.from_dict({"folder_name": "함", "미래 설정": True})
        self.assertEqual(rules.folder_name, "함")


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.desktop = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def test_plan_keeps_folders_shortcuts_recent_files_and_exclusions(self):
        touch(self.desktop / "보고서.docx", age_minutes=90)
        touch(self.desktop / "방금 만든 메모.txt", age_minutes=1)
        touch(self.desktop / "발표.lnk", age_minutes=90)
        touch(self.desktop / "급한 메모.docx", age_minutes=90)
        (self.desktop / "작업 폴더").mkdir()
        rules = core.TidyRules(exclude_names=("급한 메모.docx",))
        plan = core.build_plan(self.desktop, rules, now=time.time())
        reasons = {item.path.name: item.reason for item in plan.skipped}
        self.assertEqual(reasons["방금 만든 메모.txt"], "방금 만든 파일")
        self.assertEqual(reasons["발표.lnk"], "바로가기는 그대로")
        self.assertEqual(reasons["급한 메모.docx"], "정리하지 않기로 한 파일")
        self.assertEqual(reasons["작업 폴더"], "폴더는 그대로")
        self.assertEqual(plan.move_names(), ["보고서.docx"])
        self.assertEqual(plan.file_count, 4)

    @unittest.skipUnless(os.name == "nt", "Windows 숨김 속성 검사")
    def test_hidden_files_stay_on_the_desktop(self):
        import ctypes
        hidden = touch(self.desktop / "숨김.txt", age_minutes=90)
        ctypes.windll.kernel32.SetFileAttributesW(str(hidden), 0x2)
        plan = core.build_plan(self.desktop, core.TidyRules(), now=time.time())
        self.assertEqual(plan.moves, [])
        self.assertIn("숨김 파일", [item.reason for item in plan.skipped])

    def test_globs_and_extensions_are_excluded(self):
        touch(self.desktop / "보고서-최종.docx", age_minutes=90)
        touch(self.desktop / "설치.exe", age_minutes=90)
        touch(self.desktop / "메모.txt", age_minutes=90)
        rules = core.TidyRules(exclude_globs=("보고서*",), exclude_extensions=("exe",))
        plan = core.build_plan(self.desktop, rules, now=time.time())
        self.assertEqual(plan.move_names(), ["메모.txt"])

    def test_plan_groups_by_kind_and_never_overwrites(self):
        touch(self.desktop / "사진.png", age_minutes=90)
        touch(self.desktop / "메모.txt", age_minutes=90)
        touch(self.desktop / core.DEFAULT_FOLDER_NAME / "사진" / "사진.png", age_minutes=90)
        plan = core.build_plan(self.desktop, core.TidyRules(), now=time.time())
        moves = {move.name: move.destination for move in plan.moves}
        self.assertEqual(moves["사진.png"].name, "사진 (2).png")
        self.assertEqual(moves["사진.png"].parent.name, "사진")
        self.assertEqual(moves["메모.txt"].parent.name, "문서")

    def test_flat_layout_uses_the_tidy_folder_only(self):
        touch(self.desktop / "사진.png", age_minutes=90)
        rules = core.TidyRules(organize_by_kind=False)
        plan = core.build_plan(self.desktop, rules, now=time.time())
        self.assertEqual(plan.moves[0].destination,
                         self.desktop / core.DEFAULT_FOLDER_NAME / "사진.png")

    def test_auto_waits_until_the_desktop_is_cluttered(self):
        for index in range(3):
            touch(self.desktop / f"파일{index}.txt", age_minutes=90)
        quiet = core.build_plan(self.desktop, core.TidyRules(clutter_threshold=5),
                                now=time.time(), auto=True)
        self.assertFalse(quiet.cluttered)
        self.assertEqual(quiet.moves, [])
        busy = core.build_plan(self.desktop, core.TidyRules(clutter_threshold=3),
                               now=time.time(), auto=True, limit=2)
        self.assertTrue(busy.cluttered)
        self.assertEqual(busy.move_count, 2)

    def test_auto_skips_files_made_a_moment_ago_but_manual_does_not(self):
        touch(self.desktop / "방금.txt", age_minutes=10)
        rules = core.TidyRules(auto_min_age_minutes=30, manual_min_age_minutes=2,
                               clutter_threshold=1)
        self.assertEqual(core.build_plan(self.desktop, rules, auto=True).moves, [])
        self.assertEqual(len(core.build_plan(self.desktop, rules).moves), 1)

    def test_recent_days_rule_keeps_a_whole_window(self):
        touch(self.desktop / "어제.txt", age_minutes=24 * 60)
        touch(self.desktop / "지난달.txt", age_minutes=24 * 60 * 40)
        rules = core.TidyRules(keep_recent_days=2)
        plan = core.build_plan(self.desktop, rules, now=time.time())
        self.assertEqual(plan.move_names(), ["지난달.txt"])


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.desktop = Path(self.temporary.name)
        self.root = self.desktop / core.DEFAULT_FOLDER_NAME

    def tearDown(self):
        self.temporary.cleanup()

    def test_step_moves_files_and_writes_one_journal(self):
        touch(self.desktop / "보고서.docx", age_minutes=90)
        touch(self.desktop / "사진.png", age_minutes=90)
        plan = core.build_plan(self.desktop, core.TidyRules(), now=time.time())
        executor = core.TidyExecutor(plan)
        self.assertFalse(executor.step(1))
        self.assertEqual(executor.result.moved, 0)
        self.assertTrue(executor.step(10))
        self.assertEqual(executor.result.moved, 2)
        self.assertTrue((self.root / "문서" / "보고서.docx").is_file())
        self.assertTrue((self.root / "사진" / "사진.png").is_file())
        self.assertTrue(executor.result.journal.is_file())
        self.assertEqual(core.latest_journal(self.root), executor.result.journal)

    def test_step_one_moves_exactly_one_file_and_peek_names_it(self):
        touch(self.desktop / "보고서.docx", age_minutes=90)
        touch(self.desktop / "사진.png", age_minutes=90)
        plan = core.build_plan(self.desktop, core.TidyRules(), now=time.time())
        executor = core.TidyExecutor(plan)
        self.assertEqual(executor.peek(), plan.moves[0])
        move, moved = executor.step_one()
        self.assertEqual(move, plan.moves[0])
        self.assertTrue(moved)
        self.assertEqual(len(executor.moved), 1)
        self.assertEqual(executor.result.moved, 0)  # the result is filled when the run ends
        self.assertIsNone(core.latest_journal(self.root))  # journal waits for the end
        self.assertEqual(executor.peek(), plan.moves[1])
        self.assertTrue((self.desktop / "사진.png").is_file())
        self.assertEqual(executor.step_one(), (plan.moves[1], True))
        self.assertIsNone(executor.step_one())
        self.assertEqual(executor.result.moved, 2)
        self.assertTrue(executor.result.journal.is_file())

    def test_step_one_reports_a_file_that_vanished_as_not_moved(self):
        touch(self.desktop / "보고서.docx", age_minutes=90)
        touch(self.desktop / "사진.png", age_minutes=90)
        plan = core.build_plan(self.desktop, core.TidyRules(), now=time.time())
        (self.desktop / "보고서.docx").unlink()
        executor = core.TidyExecutor(plan)
        self.assertEqual(executor.step_one(), (plan.moves[0], False))
        self.assertEqual((executor.result.moved, executor.result.failed), (0, 0))
        self.assertEqual(executor.peek(), plan.moves[1])

    def test_execution_never_overwrites_a_file_that_appeared_later(self):
        touch(self.desktop / "보고서.docx", text="원본", age_minutes=90)
        plan = core.build_plan(self.desktop, core.TidyRules(organize_by_kind=False),
                               now=time.time())
        destination = plan.moves[0].destination
        destination.parent.mkdir(parents=True)
        destination.write_text("나중에 생긴 파일", encoding="utf-8")
        executor = core.TidyExecutor(plan)
        self.assertTrue(executor.step(10))
        self.assertEqual(destination.read_text(encoding="utf-8"), "나중에 생긴 파일")
        self.assertEqual(executor.moved[0][1].name, "보고서 (2).docx")
        self.assertEqual(executor.moved[0][1].read_text(encoding="utf-8"), "원본")

    def test_undo_restores_files_and_removes_empty_kind_folders(self):
        touch(self.desktop / "보고서.docx", age_minutes=90)
        touch(self.desktop / "사진.png", age_minutes=90)
        plan = core.build_plan(self.desktop, core.TidyRules(), now=time.time())
        executor = core.TidyExecutor(plan)
        executor.step(10)
        result = core.undo_last(self.root)
        self.assertEqual(result.restored, 2)
        self.assertEqual(result.blocked, 0)
        self.assertTrue((self.desktop / "보고서.docx").is_file())
        self.assertTrue((self.desktop / "사진.png").is_file())
        self.assertFalse((self.root / "문서").exists())
        self.assertFalse((self.root / "사진").exists())
        self.assertIsNone(core.latest_journal(self.root))

    def test_undo_never_overwrites_and_keeps_the_journal_for_a_retry(self):
        touch(self.desktop / "보고서.docx", text="정리 전", age_minutes=90)
        plan = core.build_plan(self.desktop, core.TidyRules(organize_by_kind=False),
                               now=time.time())
        core.TidyExecutor(plan).step(10)
        touch(self.desktop / "보고서.docx", text="새 파일", age_minutes=1)
        result = core.undo_last(self.root)
        self.assertEqual(result.restored, 0)
        self.assertEqual(result.blocked, 1)
        self.assertEqual((self.desktop / "보고서.docx").read_text(encoding="utf-8"),
                         "새 파일")
        self.assertIsNotNone(core.latest_journal(self.root))

    def test_second_undo_has_nothing_left(self):
        touch(self.desktop / "보고서.docx", age_minutes=90)
        plan = core.build_plan(self.desktop, core.TidyRules(), now=time.time())
        core.TidyExecutor(plan).step(10)
        first = core.undo_last(self.root)
        self.assertEqual(first.restored, 1)
        second = core.undo_last(self.root)
        self.assertIsNone(second.journal)
        self.assertEqual(second.restored, 0)

    def test_undo_ignores_a_journal_from_another_folder(self):
        other = self.desktop / "다른 함"
        touch(self.desktop / "보고서.docx", age_minutes=90)
        plan = core.build_plan(self.desktop, core.TidyRules(folder_name="다른 함"),
                               now=time.time())
        core.TidyExecutor(plan).step(10)
        journal = core.latest_journal(other)
        self.assertIsNotNone(journal)
        self.assertEqual(core.undo_last(self.root).restored, 0)
        self.assertTrue(journal.is_file())


class DesktopDirectoryTests(unittest.TestCase):
    def test_environment_override_points_at_a_test_desktop(self):
        with tempfile.TemporaryDirectory() as temporary:
            with mock.patch.dict(os.environ, {"SYEONPET_DESKTOP_DIR": temporary}):
                self.assertEqual(core.desktop_directory(), Path(temporary))

    def test_missing_override_returns_none(self):
        with tempfile.TemporaryDirectory() as temporary:
            missing = str(Path(temporary) / "없는 폴더")
            with mock.patch.dict(os.environ, {"SYEONPET_DESKTOP_DIR": missing}):
                self.assertIsNone(core.desktop_directory())


if __name__ == "__main__":
    unittest.main()
