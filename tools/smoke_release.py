"""Exercise a portable ZIP in an isolated temporary directory on Windows.

This creates only synthetic data, replaces main.py only in the temporary
extraction, runs that copy's native launcher, and closes its own test process.
It never launches or terminates an existing user instance.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

WRAPPER = '''from pathlib import Path
import json
from PySide6.QtCore import QObject, QSettings, QTimer, Signal

# Redirect every default-format QSettings store before production code loads.
# The real app uses QSettings("SyeonPet", "PetPreferences") for onboarding and
# preferences; without this it would read/write the user's HKCU hive.
QA_QSETTINGS = Path.cwd() / "qa-settings"
QA_QSETTINGS.mkdir(parents=True, exist_ok=True)
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                  str(QA_QSETTINGS))
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.SystemScope,
                  str(QA_QSETTINGS))

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication
import _production_main as entry
import atelier_ui
from syeonpet.atelier import credentials
from syeonpet.atelier.credentials import CloudflareCredentials
from syeonpet.atelier.gallery import Gallery
from syeonpet.atelier.models import GeneratedImage

QA_SETTINGS = QA_QSETTINGS / "atelier.ini"

class IsolatedAtelierWindow(atelier_ui.AtelierWindow):
    def __init__(self, *args, **kwargs):
        settings = QSettings(str(QA_SETTINGS), QSettings.Format.IniFormat)
        settings.setFallbacksEnabled(False)
        settings.setValue("external_ack_pollinations", True)
        settings.sync()
        kwargs.update(
            gallery=Gallery(Path.cwd() / "qa-gallery"),
            settings=settings,
            confirm_external=lambda: True,
            confirm_delete=lambda: True,
        )
        super().__init__(*args, **kwargs)

class FakeGenerateWorker(QObject):
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()
    finished = Signal()
    def __init__(self, prompt, parent=None, *, provider="pollinations", account_id="", api_token=""):
        super().__init__(parent)
    def start(self):
        image = QImage(48, 36, QImage.Format.Format_RGB32)
        image.fill(QColor("#7da889"))
        from PySide6.QtCore import QBuffer, QIODevice
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "JPEG", 90)
        data = bytes(buffer.data())
        buffer.close()
        self.succeeded.emit(GeneratedImage(data=data, media_type="image/jpeg",
                                           provider="pollinations-classic", model="sana", steps=None))
        self.finished.emit()
    def cancel(self):
        pass
    def isRunning(self):
        return False

class TestApplication(QApplication):
    def __init__(self, args):
        super().__init__(args)
        QTimer.singleShot(1800, self.check)
        QTimer.singleShot(9000, lambda: self.exit(2))
    def check(self):
        windows = [item for item in self.topLevelWidgets() if isinstance(item, IsolatedAtelierWindow)]
        if len(windows) != 1:
            self.exit(3)
            return
        win = windows[0]
        win.show_near_pet()
        win.idea_input.setPlainText("비 오는 날 창가에서 책 읽는 고양이")
        win.style_cards["postcard"].click()
        win._generate_clicked()
        self.win = win
        QTimer.singleShot(250, self.done)
    def done(self):
        win = self.win
        if win._busy_kind is not None:
            QTimer.singleShot(50, self.done)
            return
        items = win.gallery.items()
        image_files = list((Path.cwd() / "qa-gallery" / "images").glob("*.jpg"))
        if len(items) != 1 or len(image_files) != 1 or win._current_item is None:
            self.exit(4)
            return
        report = {
            "atelier_result": True,
            "slim_window_ready": True,
            "accountless_default": True,
            "local_gallery_saved": True,
            "synthetic_free_image_worker": True,
            "external_network_used_by_ai": False,
        }
        Path("qa-result.json").write_text(json.dumps(report), encoding="utf-8")
        self.quit()

class NoNetworkUpdatePreparer(QObject):
    completed = Signal(object)
    def __init__(self, install_root, parent=None, enabled=False):
        super().__init__(parent)
        self.enabled = bool(enabled)
    def check(self, manual=False):
        return None
    def begin_shutdown(self):
        pass
    def cancel_shutdown(self):
        pass
    def notify_ready(self):
        return None

# Prove the default flow needs no stored account: the only image worker is
# the synthetic QObject below, and no Cloudflare credentials are available.
credentials.load_credentials = lambda: None
atelier_ui.GenerateWorker = FakeGenerateWorker
entry.AtelierWindow = IsolatedAtelierWindow
entry.UpdatePreparer = NoNetworkUpdatePreparer
entry.QApplication = TestApplication
raise SystemExit(entry.main())
'''


PRIVATE_POLICY_ZERO_FIELDS = (
    "network_attempts",
    "public_prepare_calls",
)
PRIVATE_POLICY_EXPECTED_COUNTS = {
    "bootstrap_calls": 1,
    "wait_for_restart_calls": 1,
    "notify_ready_calls": 1,
    "startup_update_checks": 1,
    "private_prepare_calls": 1,
}
PUBLIC_POLICY_ZERO_FIELDS = (
    "network_attempts",
    "private_prepare_calls",
)
PUBLIC_POLICY_EXPECTED_COUNTS = {
    "bootstrap_calls": 1,
    "wait_for_restart_calls": 1,
    "notify_ready_calls": 1,
    "startup_update_checks": 1,
    "public_prepare_calls": 1,
}


# This second wrapper runs the real production entry point, not the synthetic
# Atelier window above. It proves the private build performs its automatic
# startup check through the private feed, never the public updater, and makes
# no real socket connection with a synthetic token.
PRIVATE_POLICY_WRAPPER = r'''from pathlib import Path
import errno
import json
import runpy
import socket

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication

import version

QA_QSETTINGS = Path.cwd() / "qa-private-settings"
QA_QSETTINGS.mkdir(parents=True, exist_ok=True)
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                  str(QA_QSETTINGS))
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.SystemScope,
                  str(QA_QSETTINGS))

import updater_switch
import updater_ui
import updater_core
import private_update

CALLS = {name: 0 for name in (
    "bootstrap_calls",
    "wait_for_restart_calls",
    "notify_ready_calls",
    "startup_update_checks",
    "network_attempts",
    "private_prepare_calls",
    "public_prepare_calls",
    "qapplication_exec_calls",
)}


def _record(name):
    def called(*args, **kwargs):
        CALLS[name] += 1
        return None
    return called


_real_check = updater_ui.UpdatePreparer.check


def _check(self, manual=False):
    CALLS["startup_update_checks"] += 1
    return _real_check(self, manual=manual)


def _private_prepare(current_version, state_dir, public_key, token):
    CALLS["private_prepare_calls"] += 1
    if version.DISTRIBUTION_CHANNEL != "private":
        raise AssertionError("public build must not use the private updater")
    return {"status": "current", "version": version.APP_VERSION, "staged_path": ""}


def _public_prepare(*args, **kwargs):
    CALLS["public_prepare_calls"] += 1
    if version.DISTRIBUTION_CHANNEL != "public":
        raise AssertionError("private build must not use the public updater")
    return {"status": "current", "version": version.APP_VERSION, "staged_path": ""}


def _blocked_connect(self, address):
    CALLS["network_attempts"] += 1
    raise OSError("private-policy probe blocked a socket connection")


def _blocked_connect_ex(self, address):
    CALLS["network_attempts"] += 1
    return errno.ECONNREFUSED


updater_switch.bootstrap = _record("bootstrap_calls")
updater_switch.wait_for_restart = _record("wait_for_restart_calls")
updater_switch.notify_ready = _record("notify_ready_calls")
updater_ui.UpdatePreparer.check = _check
private_update.load_token = lambda: "ghp_synthetic_smoke_token_abcdefghijklmnopqrstuvwxyz"
private_update.prepare_private_update = _private_prepare
updater_core.prepare_update = _public_prepare
socket.socket.connect = _blocked_connect
socket.socket.connect_ex = _blocked_connect_ex

_real_exec = QApplication.exec


def _short_exec():
    CALLS["qapplication_exec_calls"] += 1
    app = QApplication.instance()
    if app is not None:
        QTimer.singleShot(3500, app.quit)
    return _real_exec()


# PySide6 exposes QApplication.exec() as a static method; assigning a plain
# function would incorrectly pass the instance as its first argument.
QApplication.exec = staticmethod(_short_exec)

report = {
    "production_main_started": True,
    "production_main_completed": False,
    "production_main_exit_code": 1,
    "production_main_error": "",
}
exit_code = 1
try:
    runpy.run_path(str(Path.cwd() / "_production_main.py"), run_name="__main__")
    exit_code = 0
    report["production_main_completed"] = True
except SystemExit as exc:
    code = exc.code
    exit_code = code if isinstance(code, int) else (0 if code is None else 1)
    report["production_main_completed"] = exit_code == 0
except BaseException as exc:
    report["production_main_error"] = (type(exc).__name__ + ": " + str(exc))[:400]
    exit_code = 1
report["production_main_exit_code"] = exit_code
report.update(CALLS)
report["auto_update_enabled"] = version.AUTO_UPDATE_ENABLED is True
report["distribution_channel"] = str(version.DISTRIBUTION_CHANNEL)
Path("qa-private-policy.json").write_text(json.dumps(report), encoding="utf-8")
raise SystemExit(0 if exit_code == 0 and not report["production_main_error"] else 1)
'''


def validate_private_policy(report: dict) -> bool:
    """Fail unless private startup checked only the private feed without network."""
    if report.get("distribution_channel") != "private":
        raise RuntimeError(f"Private policy probe saw channel={report.get('distribution_channel')!r}")
    if report.get("auto_update_enabled") is not True:
        raise RuntimeError("Private policy probe requires AUTO_UPDATE_ENABLED=True")
    for key, expected in PRIVATE_POLICY_EXPECTED_COUNTS.items():
        if report.get(key) != expected:
            raise RuntimeError(f"Private policy probe recorded {key}={report.get(key)!r}, expected {expected}")
    for key in PRIVATE_POLICY_ZERO_FIELDS:
        if report.get(key) != 0:
            raise RuntimeError(f"Private policy probe recorded {key}={report.get(key)!r}")
    if report.get("production_main_started") is not True:
        raise RuntimeError("Private policy probe did not start production main")
    if report.get("production_main_completed") is not True:
        raise RuntimeError(f"Private policy probe did not finish production main: {report!r}")
    if report.get("qapplication_exec_calls", 0) < 1:
        raise RuntimeError("Private policy probe never reached QApplication.exec")
    if report.get("production_main_exit_code") != 0 or report.get("production_main_error"):
        raise RuntimeError(f"Private production main failed: {report!r}")
    return True


def validate_public_policy(report: dict) -> bool:
    """Fail unless the public build checked only the public signed feed without network."""
    if report.get("distribution_channel") != "public":
        raise RuntimeError(f"Public policy probe saw channel={report.get('distribution_channel')!r}")
    if report.get("auto_update_enabled") is not True:
        raise RuntimeError("Public policy probe requires AUTO_UPDATE_ENABLED=True")
    for key, expected in PUBLIC_POLICY_EXPECTED_COUNTS.items():
        if report.get(key) != expected:
            raise RuntimeError(f"Public policy probe recorded {key}={report.get(key)!r}, expected {expected}")
    for key in PUBLIC_POLICY_ZERO_FIELDS:
        if report.get(key) != 0:
            raise RuntimeError(f"Public policy probe recorded {key}={report.get(key)!r}")
    if report.get("production_main_started") is not True:
        raise RuntimeError("Public policy probe did not start production main")
    if report.get("production_main_completed") is not True:
        raise RuntimeError(f"Public policy probe did not finish production main: {report!r}")
    if report.get("qapplication_exec_calls", 0) < 1:
        raise RuntimeError("Public policy probe never reached QApplication.exec")
    if report.get("production_main_exit_code") != 0 or report.get("production_main_error"):
        raise RuntimeError(f"Public production main failed: {report!r}")
    return True


def run(archive_path: Path) -> None:
    if os.name != "nt":
        raise RuntimeError("Windows is required")
    with tempfile.TemporaryDirectory(prefix="syeon-release-smoke-") as tmp:
        root = Path(tmp).resolve()
        with zipfile.ZipFile(archive_path) as archive:
            names = archive.namelist()
            if len(set(names)) != len(names) or sum(item.file_size for item in archive.infolist()) > 500_000_000:
                raise ValueError("Invalid or unexpectedly large archive")
            for name in names:
                parts = PurePosixPath(name).parts
                if not parts or name.startswith("/") or ".." in parts or "\\" in name or ":" in name:
                    raise ValueError("Unsafe archive path")
            archive.extractall(root)
        env = os.environ.copy()
        env.pop("QT_QPA_PLATFORM", None)
        # Keep possible test-only application data separate from the user's.
        env["APPDATA"] = str(root / "qa-appdata")
        env["LOCALAPPDATA"] = str(root / "qa-localappdata")

        def launch(wrapper: str) -> subprocess.CompletedProcess:
            (root / "main.py").write_text(wrapper, encoding="utf-8")
            return subprocess.run([str(root / "SyeonPet.exe")], cwd=root, env=env,
                                  timeout=30, check=False,
                                  creationflags=subprocess.CREATE_NO_WINDOW)

        (root / "main.py").rename(root / "_production_main.py")
        result = launch(WRAPPER)
        report = root / "qa-result.json"
        if result.returncode != 0 or not report.is_file():
            raise RuntimeError(f"Isolated GUI smoke failed: exit={result.returncode}, report={report.exists()}")
        result_report = json.loads(report.read_text(encoding="utf-8"))
        if not (all(result_report.get(key) is True for key in
                    ("atelier_result", "slim_window_ready", "accountless_default", "local_gallery_saved",
                     "synthetic_free_image_worker"))
                 and result_report.get("external_network_used_by_ai") is False):
            raise RuntimeError(f"Atelier smoke result was incomplete: {result_report!r}")
        print("PASS: extracted native launcher opened Qt pet and saved a synthetic Atelier image locally")
        print("LIMIT: synthetic image worker, no real external AI request, no user files, no other Windows machine")

        private_report_path = root / "qa-private-policy.json"
        private_result = launch(PRIVATE_POLICY_WRAPPER)
        if not private_report_path.is_file():
            raise RuntimeError(
                f"Private policy probe did not report: exit={private_result.returncode}")
        private_report = json.loads(private_report_path.read_text(encoding="utf-8"))
        channel = private_report.get("distribution_channel")
        if channel == "private":
            validator, rejected_updater = validate_private_policy, "public"
        elif channel == "public":
            validator, rejected_updater = validate_public_policy, "private"
        else:
            raise RuntimeError(f"Update policy probe saw an unknown channel: {channel!r}")
        try:
            validator(private_report)
        except RuntimeError as exc:
            raise RuntimeError(f"{channel.title()} policy probe failed: {private_report!r}") from exc
        if private_result.returncode != 0:
            raise RuntimeError(
                f"{channel.title()} policy probe exited {private_result.returncode}: {private_report!r}")
        print(f"PASS: production __main__ {channel} startup ran its {channel} update check "
              f"without the {rejected_updater} updater or a socket connection")
        print(f"LIMIT: {channel} policy probe pumps the event loop briefly; it does not "
              "install, update, or call external AI")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    run(parser.parse_args().archive.resolve(strict=True))
