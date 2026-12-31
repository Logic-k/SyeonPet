"""Run repository regressions with temporary user state and loopback-only networking."""
from contextlib import ExitStack
import ipaddress
import os
from pathlib import Path
import socket
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "Lib/site-packages"), str(ROOT / "tests")]
REAL_DNS = socket.getaddrinfo
REAL_CONNECT = socket.socket.connect

# Quiet Atelier's default gate covers the slim shipped product and retained
# infrastructure. Legacy office-tool tests stay in git history and are
# intentionally excluded from this default suite.
ACTIVE_TESTS = (
    "test_atelier_core", "test_atelier_ui", "test_prompt_optimizer_eval",
    "test_private_distribution", "test_private_update", "test_runtime_resilience",
    "test_ai_secrets", "test_pet_click",
    "test_pet_motion", "test_motion_calm", "test_motion_continuity",
    "test_behavior_continuity", "test_reduced_motion", "test_dual_monitor",
    "test_wardrobe", "test_wardrobe_presets", "test_wardrobe_packs",
    "test_bridge_wardrobe", "test_extra_motions", "test_extra_motion_assets",
    "test_thinking_behavior", "test_thinking_asset", "test_thinking_sprite_asset",
    "test_focus_timer", "test_theme_surfaces",
    "test_update_checker", "test_updater_core", "test_updater_switch",
    "test_release_package", "test_setup_installer", "test_sign_update",
)


def local_dns(host, *args, **kwargs):
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise socket.gaierror(socket.EAI_NONAME, "Tests block external DNS")
    return REAL_DNS(host, *args, **kwargs)


def local_connect(connection, address):
    try:
        allowed = ipaddress.ip_address(address[0]).is_loopback
    except ValueError:
        allowed = False
    if not allowed:
        raise OSError("Tests block external TCP")
    return REAL_CONNECT(connection, address)


def run():
    with tempfile.TemporaryDirectory(prefix="syeon-tests-") as temporary, ExitStack() as stack:
        data = Path(temporary)
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ["LOCALAPPDATA"] = str(data / "local")
        os.environ["APPDATA"] = str(data / "roaming")
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        import main as entry
        import pet
        import wardrobe

        app = QApplication.instance() or QApplication([])

        def settings_factory(organization, application):
            if isinstance(application, str):
                settings = QSettings(str(data / (application + ".ini")), QSettings.Format.IniFormat)
                settings.setFallbacksEnabled(False)
                return settings
            return QSettings(organization, application)

        for module in (entry, pet, wardrobe):
            if hasattr(module, "QSettings"):
                stack.enter_context(patch.object(module, "QSettings", side_effect=settings_factory))
        for module in (pet, wardrobe):
            stack.enter_context(patch.object(module, "pack_root", return_value=data / "packs"))
        clipboard_state = {"text": ""}
        clipboard = SimpleNamespace(setText=lambda value: clipboard_state.__setitem__("text", value),
                                    text=lambda: clipboard_state["text"])
        stack.enter_context(patch.object(QApplication, "clipboard", return_value=clipboard))
        stack.enter_context(patch.object(socket, "getaddrinfo", side_effect=local_dns))
        stack.enter_context(patch.object(socket.socket, "connect", new=local_connect))
        suite = unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:] or ACTIVE_TESTS)
        print(f"QA_SUITE_COUNT={suite.countTestCases()}", flush=True)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        app.closeAllWindows()
        app.processEvents()
        print(f"QA_RESULT tests={result.testsRun} failures={len(result.failures)} "
              f"errors={len(result.errors)} skipped={len(result.skipped)}", flush=True)
        return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run())
