"""Private distribution policy tests; no network, real updates, or user data."""
from __future__ import annotations

import os
import threading
import tempfile
import time
import unittest
import importlib.util
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

import main
import updater_ui
from updater_ui import UpdatePreparer
from version import (APP_VERSION, AUTO_UPDATE_ENABLED, DISTRIBUTION_CHANNEL,
                      PRIVATE_UPDATE_GUIDE, PRIVATE_UPDATE_OWNER, PRIVATE_UPDATE_REPO)
from update_trust import PRIVATE_PUBLIC_KEY_BYTES, PUBLIC_KEY_BYTES

SMOKE_PATH = Path(__file__).resolve().parents[1] / "tools" / "smoke_release.py"
ROOT = Path(__file__).resolve().parents[1]
_smoke_spec = importlib.util.spec_from_file_location("syeon_smoke_release", SMOKE_PATH)
smoke_release = importlib.util.module_from_spec(_smoke_spec)
_smoke_spec.loader.exec_module(smoke_release)


class PrivateDistributionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="syeon-private-update-test-")
        self.root = Path(self.temp.name)
        # These regression tests exercise the separately built private-channel
        # code path even in the public release source tree.
        self._channel = patch.object(updater_ui, "DISTRIBUTION_CHANNEL", "private")
        self._channel.start()
        self.addCleanup(self._channel.stop)

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def close_dialogs(dialogs):
        for box in list(dialogs):
            box.close()
        dialogs.clear()

    def test_public_policy_constants(self):
        self.assertEqual(DISTRIBUTION_CHANNEL, "public")
        self.assertIs(AUTO_UPDATE_ENABLED, True)
        self.assertTrue(APP_VERSION)
        # Constants for the separately built private channel remain compatible.
        self.assertEqual(PRIVATE_UPDATE_OWNER, "Logic-k")
        self.assertEqual(PRIVATE_UPDATE_REPO, "SyeonPet-Private")
        self.assertIn("비공개 GitHub 저장소", PRIVATE_UPDATE_GUIDE)

    def test_quit_blocks_update_queue_before_slow_shutdown_and_cancels_on_abort_paths(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        start = source.index("    def quit_app(restart=False):")
        end = source.index("    def open_private_token_dialog", start)
        block = source[start:end]
        self.assertLess(block.index("update_checker.begin_shutdown()"),
                        block.index("updater_switch.pending_version"))
        self.assertLess(block.index("update_checker.begin_shutdown()"),
                        block.index("atelier.shutdown("))
        self.assertGreaterEqual(block.count("update_checker.cancel_shutdown()"), 3)

    def test_smoke_probe_runs_real_private_production_startup(self):
        source = SMOKE_PATH.read_text(encoding="utf-8")
        for required in (
            "runpy.run_path",
            'run_name="__main__"',
            "updater_switch.bootstrap",
            "updater_switch.wait_for_restart",
            "updater_switch.notify_ready",
            "updater_ui.UpdatePreparer.check",
            "private_update.prepare_private_update",
            "updater_core.prepare_update",
            "socket.socket.connect =",
            "socket.socket.connect_ex =",
            "QApplication.exec",
            "QSettings.setDefaultFormat",
            "qa-private-settings",
            "validate_private_policy",
            "AUTO_UPDATE_ENABLED",
            "FakeGenerateWorker",
        ):
            self.assertIn(required, source)
        self.assertEqual(smoke_release.PRIVATE_POLICY_ZERO_FIELDS,
                         ("network_attempts", "public_prepare_calls"))
        self.assertEqual(smoke_release.PRIVATE_POLICY_EXPECTED_COUNTS, {
            "bootstrap_calls": 1,
            "wait_for_restart_calls": 1,
            "notify_ready_calls": 1,
            "startup_update_checks": 1,
            "private_prepare_calls": 1,
        })

    def test_smoke_probe_validation_rejects_any_public_or_network_activity(self):
        valid = {
            "distribution_channel": "private",
            "auto_update_enabled": True,
            "bootstrap_calls": 1,
            "wait_for_restart_calls": 1,
            "notify_ready_calls": 1,
            "startup_update_checks": 1,
            "private_prepare_calls": 1,
            "public_prepare_calls": 0,
            "network_attempts": 0,
            "qapplication_exec_calls": 1,
            "production_main_started": True,
            "production_main_completed": True,
            "production_main_exit_code": 0,
            "production_main_error": "",
        }
        self.assertTrue(smoke_release.validate_private_policy(valid))

        for key in smoke_release.PRIVATE_POLICY_ZERO_FIELDS:
            with self.subTest(field=key):
                invalid = dict(valid)
                invalid[key] = 1
                with self.assertRaises(RuntimeError):
                    smoke_release.validate_private_policy(invalid)

        for key, expected in smoke_release.PRIVATE_POLICY_EXPECTED_COUNTS.items():
            for value in (0, expected + 1):
                with self.subTest(count_field=key, value=value):
                    invalid = dict(valid)
                    invalid[key] = value
                    with self.assertRaises(RuntimeError):
                        smoke_release.validate_private_policy(invalid)

        for key, value in (
            ("auto_update_enabled", False),
            ("distribution_channel", "public"),
            ("production_main_started", False),
            ("production_main_completed", False),
            ("qapplication_exec_calls", 0),
            ("production_main_exit_code", 1),
            ("production_main_error", "RuntimeError: startup failed"),
        ):
            with self.subTest(field=key):
                invalid = dict(valid)
                invalid[key] = value
                with self.assertRaises(RuntimeError):
                    smoke_release.validate_private_policy(invalid)

    def test_smoke_public_policy_requires_public_updater_without_network_or_private_path(self):
        valid = {
            "distribution_channel": "public",
            "auto_update_enabled": True,
            "bootstrap_calls": 1,
            "wait_for_restart_calls": 1,
            "notify_ready_calls": 1,
            "startup_update_checks": 1,
            "private_prepare_calls": 0,
            "public_prepare_calls": 1,
            "network_attempts": 0,
            "qapplication_exec_calls": 1,
            "production_main_started": True,
            "production_main_completed": True,
            "production_main_exit_code": 0,
            "production_main_error": "",
        }
        self.assertEqual(smoke_release.PUBLIC_POLICY_ZERO_FIELDS,
                         ("network_attempts", "private_prepare_calls"))
        self.assertEqual(smoke_release.PUBLIC_POLICY_EXPECTED_COUNTS, {
            "bootstrap_calls": 1,
            "wait_for_restart_calls": 1,
            "notify_ready_calls": 1,
            "startup_update_checks": 1,
            "public_prepare_calls": 1,
        })
        self.assertTrue(smoke_release.validate_public_policy(valid))
        for field in smoke_release.PUBLIC_POLICY_ZERO_FIELDS:
            with self.subTest(field=field):
                invalid = dict(valid)
                invalid[field] = 1
                with self.assertRaises(RuntimeError):
                    smoke_release.validate_public_policy(invalid)
        for field, value in (
            ("distribution_channel", "private"),
            ("auto_update_enabled", False),
            ("public_prepare_calls", 0),
            ("startup_update_checks", 0),
            ("qapplication_exec_calls", 0),
            ("production_main_exit_code", 1),
            ("production_main_error", "RuntimeError: startup failed"),
        ):
            with self.subTest(field=field):
                invalid = dict(valid)
                invalid[field] = value
                with self.assertRaises(RuntimeError):
                    smoke_release.validate_public_policy(invalid)

    def test_disabled_manual_check_is_immediate_without_thread_or_network(self):
        service = UpdatePreparer(self.root, enabled=False)
        self.assertFalse(service.enabled)
        results = []
        service.completed.connect(results.append)

        with patch.object(updater_ui.updater_core, "prepare_update",
                          side_effect=AssertionError("public update work must not start")), \
                patch.object(updater_ui.threading, "Thread",
                             side_effect=AssertionError("a worker thread must not start")):
            self.assertIsNone(service.check(manual=True))

        self.assertEqual(len(results), 1)
        result = results[0]
        self.assertEqual(result["status"], "manual")
        self.assertEqual(result["version"], APP_VERSION)
        self.assertIs(result["manual"], True)
        self.assertEqual(result["message"], PRIVATE_UPDATE_GUIDE)
        self.assertIn("비공개 GitHub 저장소", result["message"])
        self.assertFalse(service._running)

    def _wait_result(self, results, timeout=3.0):
        deadline = time.monotonic() + timeout
        while not results and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()
        self.assertTrue(results, "update worker did not emit a result")
        return results[0]

    def test_enabled_private_check_uses_saved_token_and_private_verifier(self):
        token = "ghp_private_distribution_test_token_0123456789"
        service = UpdatePreparer(self.root, enabled=True)
        results = []
        service.completed.connect(results.append)
        prepared = {"status": "current", "version": APP_VERSION, "staged_path": ""}
        with patch.object(updater_ui.private_update, "load_token", return_value=token), \
                patch.object(updater_ui.private_update, "prepare_private_update",
                             return_value=prepared) as prepare, \
                patch.object(updater_ui.updater_core, "prepare_update",
                             side_effect=AssertionError("public updater must not be called")):
            service.check(manual=True)
            result = self._wait_result(results)
        self.assertEqual(result["status"], "current")
        self.assertEqual(result["version"], APP_VERSION)
        self.assertIs(result["manual"], True)
        prepare.assert_called_once_with(
            APP_VERSION, updater_ui.updater_switch.state_directory(self.root),
            PRIVATE_PUBLIC_KEY_BYTES, token)
        self.assertNotIn(token, str(result))

    def test_enabled_public_check_uses_public_verifier_without_private_token(self):
        service = UpdatePreparer(self.root, enabled=True)
        results = []
        service.completed.connect(results.append)
        prepared = {"status": "current", "version": APP_VERSION, "staged_path": ""}
        with patch.object(updater_ui, "DISTRIBUTION_CHANNEL", "public"), \
                patch.object(updater_ui.updater_core, "prepare_update",
                             return_value=prepared) as prepare, \
                patch.object(updater_ui.private_update, "load_token",
                             side_effect=AssertionError("public update must not load a private token")), \
                patch.object(updater_ui.private_update, "prepare_private_update",
                             side_effect=AssertionError("public update must not use the private feed")):
            service.check(manual=True)
            result = self._wait_result(results)
        self.assertEqual(result["status"], "current")
        self.assertEqual(result["version"], APP_VERSION)
        self.assertIs(result["manual"], True)
        prepare.assert_called_once_with(
            APP_VERSION, updater_ui.updater_switch.state_directory(self.root), PUBLIC_KEY_BYTES)

    def test_manual_check_without_token_asks_for_connection_without_public_update(self):
        service = UpdatePreparer(self.root, enabled=True)
        results = []
        service.completed.connect(results.append)
        with patch.object(updater_ui.private_update, "load_token", return_value=None), \
                patch.object(updater_ui.private_update, "prepare_private_update",
                             side_effect=AssertionError("no token must not send")), \
                patch.object(updater_ui.updater_core, "prepare_update",
                             side_effect=AssertionError("public updater must not be called")):
            service.check(manual=True)
            result = self._wait_result(results)
        self.assertEqual(result["status"], "auth_required")
        self.assertIs(result["manual"], True)
        self.assertIn("GitHub 저장소 읽기 토큰", result["message"])
        self.assertNotIn("최신", result["message"])
        self.assertFalse(service._running)

    def test_automatic_check_without_token_is_silent(self):
        service = UpdatePreparer(self.root, enabled=True)
        results = []
        service.completed.connect(results.append)
        with patch.object(updater_ui.private_update, "load_token", return_value=None), \
                patch.object(updater_ui.private_update, "prepare_private_update",
                             side_effect=AssertionError("no token must not send")), \
                patch.object(updater_ui.updater_core, "prepare_update",
                             side_effect=AssertionError("public updater must not be called")):
            service.check(manual=False)
            deadline = time.monotonic() + 2
            while service._running and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
        self.assertEqual(results, [])
        self.assertFalse(service._running)

    def test_auth_failure_and_unreadable_token_are_not_reported_as_current(self):
        token = "ghp_private_distribution_test_token_0123456789"
        cases = (
            ("prepare_auth_error", patch.object(updater_ui.private_update, "load_token", return_value=token),
             patch.object(updater_ui.private_update, "prepare_private_update",
                          side_effect=updater_ui.private_update.PrivateUpdateAuthError("토큰이 만료되었어요.")),
             "토큰이 만료되었어요."),
            ("load_error", patch.object(updater_ui.private_update, "load_token",
                                        side_effect=updater_ui.private_update.PrivateUpdateAuthError("저장 토큰을 읽지 못했어요.")),
             patch.object(updater_ui.private_update, "prepare_private_update",
                          side_effect=AssertionError("unreadable token must not send")),
             "저장 토큰을 읽지 못했어요."),
        )
        for name, loader_patch, prepare_patch, expected in cases:
            with self.subTest(case=name):
                service = UpdatePreparer(self.root, enabled=True)
                results = []
                service.completed.connect(results.append)
                with loader_patch, prepare_patch, \
                        patch.object(updater_ui.updater_core, "prepare_update",
                                     side_effect=AssertionError("public updater must not be called")):
                    service.check(manual=True)
                    result = self._wait_result(results)
                self.assertEqual(result["status"], "auth_required")
                self.assertEqual(result["message"], expected)
                self.assertNotIn("최신", result["message"])
                self.assertIs(result["manual"], True)

    def test_manual_recheck_after_token_change_uses_new_token_not_stale_worker(self):
        old_token = "ghp_old_expired_distribution_token_0123456789"
        new_token = "ghp_new_valid_distribution_token_0123456789"
        tokens = iter((old_token, new_token))
        started = threading.Event()
        release = threading.Event()
        used_tokens = []

        def loader():
            return next(tokens)

        def prepare(current, state_dir, public_key, token):
            used_tokens.append(token)
            started.set()
            release.wait(2)
            if token == old_token:
                raise updater_ui.private_update.PrivateUpdateAuthError("이전 토큰은 만료되었어요.")
            return {"status": "current", "version": APP_VERSION, "staged_path": ""}

        service = UpdatePreparer(self.root, enabled=True)
        results = []
        service.completed.connect(results.append)
        with patch.object(updater_ui.private_update, "load_token", side_effect=loader), \
                patch.object(updater_ui.private_update, "prepare_private_update", side_effect=prepare), \
                patch.object(updater_ui.updater_core, "prepare_update",
                             side_effect=AssertionError("public updater must not be called")):
            try:
                service.check(manual=False)
                self.assertTrue(started.wait(2))
                service.check(manual=True)
                release.set()
                result = self._wait_result(results, timeout=4)
                deadline = time.monotonic() + 3
                while service._running and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.01)
            finally:
                release.set()
        self.assertEqual(used_tokens, [old_token, new_token])
        self.assertEqual(len(results), 1)
        self.assertEqual(result["status"], "current")
        self.assertIs(result["manual"], True)
        self.assertFalse(service._running)

    def test_disabled_automatic_check_and_shutdown_flags_are_safe(self):
        service = UpdatePreparer(self.root, enabled=False)
        self.assertFalse(service.enabled)
        results = []
        service.completed.connect(results.append)

        with patch.object(updater_ui.updater_core, "prepare_update",
                          side_effect=AssertionError("public update work must not start")), \
                patch.object(updater_ui.threading, "Thread",
                             side_effect=AssertionError("a worker thread must not start")):
            service.check(manual=False)

        self.assertEqual(results, [])
        service.begin_shutdown()
        self.assertTrue(service._shutting_down)
        service.cancel_shutdown()
        self.assertFalse(service._shutting_down)

    def test_restart_offer_has_no_countdown_and_later_is_safe_default(self):
        dialogs = []
        restarts = []
        self.addCleanup(self.close_dialogs, dialogs)

        with patch.object(main, "QTimer",
                          side_effect=AssertionError("a restart countdown must not be created")):
            box = main.offer_update_restart(
                "9.9.9", lambda: restarts.append("restart"), dialogs)

        self.assertIsNotNone(box)
        self.assertIn(box, dialogs)
        self.assertEqual(restarts, [])
        self.assertEqual(box.findChildren(QTimer), [])

        later = box.defaultButton()
        self.assertIsNotNone(later)
        self.assertEqual(later.text(), "나중에")
        self.assertIs(box.escapeButton(), later)
        self.assertIs(box.focusWidget(), later)

        text = box.text()
        self.assertNotIn("자동으로 다시 시작", text)
        self.assertNotIn("그대로 남아", text)
        self.assertIn("저장 이미지만", text)
        self.assertIn("저장한 이미지", text)
        self.assertIn("프롬프트", text)
        self.assertIn("직접 보관", text)

    def test_restart_offer_restarts_only_after_explicit_now_choice(self):
        dialogs = []
        restarts = []
        self.addCleanup(self.close_dialogs, dialogs)

        later_box = main.offer_update_restart(
            "9.9.9", lambda: restarts.append("restart"), dialogs)
        later_box.defaultButton().click()
        self.app.processEvents()
        self.assertEqual(restarts, [])
        self.assertNotIn(later_box, dialogs)

        now_box = main.offer_update_restart(
            "9.9.9", lambda: restarts.append("restart"), dialogs)
        now = next(button for button in now_box.buttons()
                   if button.text() == "지금 다시 시작")
        now.click()
        self.app.processEvents()
        self.assertEqual(restarts, ["restart"])
        self.assertNotIn(now_box, dialogs)


if __name__ == "__main__":
    unittest.main()
