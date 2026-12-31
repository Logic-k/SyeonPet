"""Unit and integration tests for the hardened Zero-Admin Native Setup builder."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import time
import unittest
import uuid
import zipfile
from pathlib import Path
from unittest import mock

if os.name == "nt":
    import winreg

ROOT = Path(__file__).resolve().parents[1]

import tools.build_release as release_builder
import tools.build_setup as setup_builder


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _snapshot(root: Path) -> dict[str, tuple[str, int, str]]:
    result: dict[str, tuple[str, int, str]] = {}
    if not root.exists():
        return result
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_dir():
            result[relative + "/"] = ("dir", 0, "")
        elif path.is_file():
            data = path.read_bytes()
            result[relative] = ("file", len(data), _sha256(data))
    return result


class SetupInstallerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="syeon-setup-test-")
        cls.work_dir = Path(cls.temp_dir.name)

        from version import APP_VERSION
        cls.version = APP_VERSION
        cls.zip_output = cls.work_dir / f"SyeonPet-{cls.version}-windows.zip"
        cls.setup_output = cls.work_dir / f"SyeonPet-Setup-{cls.version}.exe"

        # Build portable release zip and setup exe into the temporary directory.
        cls.zip_res = release_builder.build(ROOT, cls.zip_output, cls.version)
        cls.setup_res = setup_builder.build_setup(cls.zip_output, cls.setup_output, cls.version)
        cls.expected_names = set(release_builder.collect_files(ROOT))
        cls.expected_names.update(("사용안내.txt", "package-manifest.json"))

    @classmethod
    def tearDownClass(cls):
        cls.temp_dir.cleanup()

    def setUp(self):
        self.case_dir = Path(tempfile.mkdtemp(prefix="case-", dir=self.work_dir))
        self.desktop_dir = self.case_dir / "desktop"
        self.startmenu_dir = self.case_dir / "startmenu"
        self.desktop_dir.mkdir()
        self.startmenu_dir.mkdir()

    def run_setup(self, target: Path, *extra: str, timeout: int = 120) -> subprocess.CompletedProcess:
        cmd = [
            str(self.setup_output),
            "--silent",
            "--target-dir", str(target),
            "--desktop-dir", str(self.desktop_dir),
            "--startmenu-dir", str(self.startmenu_dir),
            "--no-launch",
            "--no-registry",
            *extra,
        ]
        return subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout
        )

    def install_fresh(self, name: str = "app") -> Path:
        target = self.case_dir / name
        result = self.run_setup(target)
        self.assertEqual(result.returncode, 0, f"Setup failed: {result.stdout} {result.stderr}")
        return target

    def write_synthetic_zip(
        self,
        path: Path,
        files: dict[str, bytes],
        *,
        manifest_files: dict[str, str] | None = None,
        version: str | None = None,
    ) -> None:
        manifest = {
            "version": version or self.version,
            "source_commit": None,
            "files": manifest_files if manifest_files is not None
            else {name: _sha256(data) for name, data in files.items()},
        }
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in files.items():
                archive.writestr(name, data)
            archive.writestr(
                "package-manifest.json",
                json.dumps(manifest, ensure_ascii=False).encode("utf-8"),
            )

    def official_placeholder_files(self) -> dict[str, bytes]:
        return {
            name: b"official-placeholder"
            for name in self.expected_names
            if name != "package-manifest.json"
        }

    def assert_no_artifacts(self, output: Path) -> None:
        self.assertFalse(os.path.lexists(output), f"unexpected setup artifact: {output}")
        self.assertFalse(
            os.path.lexists(Path(str(output) + ".sha256")),
            f"unexpected checksum artifact: {output}.sha256",
        )

    def test_setup_compilation_and_sha256_checksum(self):
        self.assertTrue(self.setup_output.is_file())
        self.assertTrue(self.setup_res["size"] > 1_000_000)
        self.assertEqual(self.setup_res["version"], self.version)

        checksum_file = Path(str(self.setup_output) + ".sha256")
        self.assertTrue(checksum_file.is_file())
        content = checksum_file.read_text(encoding="utf-8").strip()
        expected = hashlib.sha256(self.setup_output.read_bytes()).hexdigest()
        self.assertEqual(self.setup_res["sha256"], expected)
        self.assertTrue(content.startswith(expected))
        self.assertIn(self.setup_output.name, content)

        repeated_dir = self.work_dir / "reproducible"
        repeated_dir.mkdir()
        repeated = repeated_dir / self.setup_output.name
        repeated_result = setup_builder.build_setup(
            self.zip_output, repeated, self.version)
        self.assertEqual(repeated_result["sha256"], self.setup_res["sha256"])
        self.assertEqual(repeated.read_bytes(), self.setup_output.read_bytes())

    def test_validation_errors_and_exclusive_outputs(self):
        for bad_version in (
            self.version + "-beta",
            self.version + ".1",
            "v" + self.version,
            "01.2.3",
            "1.2",
        ):
            output = self.case_dir / ("bad-" + bad_version.replace(".", "_") + ".exe")
            with self.subTest(version=bad_version), self.assertRaises(ValueError):
                setup_builder.build_setup(self.zip_output, output, bad_version)
            self.assert_no_artifacts(output)

        with self.assertRaises(ValueError):
            setup_builder.build_setup(
                self.zip_output, self.case_dir / "invalid.bin", self.version
            )
        with self.assertRaises(ValueError):
            setup_builder.build_setup(
                self.zip_output,
                ROOT / f"setup-in-root-{os.getpid()}.exe",
                self.version,
            )

        # A non-standard ZIP name is rejected even when the archive is valid.
        renamed_dir = self.case_dir / "renamed"
        renamed_dir.mkdir()
        renamed = renamed_dir / f"SyeonPet-{self.version}-windows-copy.zip"
        os.link(self.zip_output, renamed)
        renamed_output = self.case_dir / "renamed.exe"
        with self.assertRaises(ValueError):
            setup_builder.build_setup(renamed, renamed_output, self.version)
        self.assert_no_artifacts(renamed_output)

        existing = self.case_dir / "existing.exe"
        existing.write_bytes(b"keep-existing")
        with self.assertRaises(FileExistsError):
            setup_builder.build_setup(self.zip_output, existing, self.version)
        self.assertEqual(existing.read_bytes(), b"keep-existing")
        self.assertFalse(os.path.lexists(Path(str(existing) + ".sha256")))

        checksum_only = self.case_dir / "checksum-only.exe"
        checksum_path = Path(str(checksum_only) + ".sha256")
        checksum_path.write_text("keep-checksum", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            setup_builder.build_setup(self.zip_output, checksum_only, self.version)
        self.assertFalse(os.path.lexists(checksum_only))
        self.assertEqual(checksum_path.read_text(encoding="utf-8"), "keep-checksum")

    def test_incomplete_or_unmanifested_zip_is_rejected_without_artifacts(self):
        output = self.case_dir / "incomplete.exe"
        zip_path = self.case_dir / f"SyeonPet-{self.version}-windows.zip"
        self.write_synthetic_zip(zip_path, {"main.py": b"print('incomplete')"})
        with self.assertRaises(ValueError):
            setup_builder.build_setup(zip_path, output, self.version)
        self.assert_no_artifacts(output)

    def test_tampered_zip_entry_is_rejected_without_artifacts(self):
        output = self.case_dir / "tampered.exe"
        zip_path = self.case_dir / f"SyeonPet-{self.version}-windows.zip"
        files = self.official_placeholder_files()
        manifest_files = {name: _sha256(b"expected") for name in files}
        files["main.py"] = b"tampered"
        self.write_synthetic_zip(zip_path, files, manifest_files=manifest_files)
        with self.assertRaises(ValueError):
            setup_builder.build_setup(zip_path, output, self.version)
        self.assert_no_artifacts(output)

    def test_extra_or_traversal_zip_entries_are_rejected_without_artifacts(self):
        for label, extra_name in (
            ("extra", "evil.exe"),
            ("traversal", "../evil.txt"),
            ("drive", "C:/evil.txt"),
            ("backslash", "bad\\evil.txt"),
        ):
            with self.subTest(kind=label):
                case = self.case_dir / label
                case.mkdir()
                zip_path = case / f"SyeonPet-{self.version}-windows.zip"
                output = case / "setup.exe"
                files = self.official_placeholder_files()
                files[extra_name] = b"evil"
                self.write_synthetic_zip(zip_path, files)
                with self.assertRaises(ValueError):
                    setup_builder.build_setup(zip_path, output, self.version)
                self.assert_no_artifacts(output)

    def test_build_verifies_and_embeds_same_private_copy(self):
        case = self.case_dir / "private-copy"
        case.mkdir()
        source = case / f"SyeonPet-{self.version}-windows.zip"
        output = case / "setup.exe"
        self.write_synthetic_zip(source, self.official_placeholder_files())
        valid_bytes = source.read_bytes()
        seen: dict[str, Path] = {}
        resource_snapshots: list[bytes] = []

        real_verify = setup_builder._verify_official_zip

        def verify_then_replace_original(path, version):
            seen["verify"] = Path(path)
            real_verify(path, version)
            # The source is hostile after validation: only the private copy
            # may be embedded, so the build must still see the verified bytes.
            source.write_bytes(b"original-replaced-after-verification")

        real_run = subprocess.run

        def run_and_capture(cmd, *args, **kwargs):
            for arg in cmd:
                if isinstance(arg, str) and arg.startswith("/resource:"):
                    resource = arg[len("/resource:"):].rsplit(",", 1)[0]
                    resource_path = Path(resource)
                    seen["resource"] = resource_path
                    resource_snapshots.append(resource_path.read_bytes())
            return real_run(cmd, *args, **kwargs)

        with mock.patch.object(
            setup_builder, "_verify_official_zip", side_effect=verify_then_replace_original
        ), mock.patch.object(
            setup_builder.subprocess, "run", side_effect=run_and_capture
        ):
            result = setup_builder.build_setup(source, output, self.version)

        self.assertTrue(output.is_file())
        self.assertEqual(result["sha256"], _sha256(output.read_bytes()))
        verify_path = seen["verify"]
        resource_path = seen["resource"]
        self.assertNotEqual(verify_path, source)
        self.assertEqual(resource_path, verify_path)
        self.assertNotEqual(resource_path, source)
        self.assertEqual(verify_path.name, f"SyeonPet-{self.version}-windows.zip")
        self.assertTrue(verify_path.parent.name.startswith("syeon-setup-build-"))
        self.assertEqual(resource_snapshots, [valid_bytes])
        self.assertEqual(source.read_bytes(), b"original-replaced-after-verification")
        self.assertFalse(verify_path.exists(), "private build copy was not cleaned up")

    def test_silent_installation_and_clean_shortcuts(self):
        install_dir = self.install_fresh()

        for name in (
            "SyeonPet.exe",
            "main.py",
            "version.py",
            "atelier_ui.py",
            "syeonpet/atelier/__init__.py",
            "syeonpet/atelier/gallery.py",
            "syeonpet/atelier/pollinations.py",
            "docs/ATELIER.md",
            "package-manifest.json",
            "사용안내.txt",
            "션_삭제하기.cmd",
            "SyeonPet-Uninstall.ps1",
            "SyeonPet-uninstall.json",
        ):
            self.assertTrue((install_dir / name).is_file(), name)
        for retired in (
            "syeonpet/finder/index_engine.py",
            "syeonpet/chat/direct_work_ui.py",
        ):
            self.assertFalse((install_dir / retired).exists(), retired)

        desktop_lnk = self.desktop_dir / "션 데스크탑 펫.lnk"
        start_lnk = self.startmenu_dir / "션 데스크탑 펫.lnk"
        self.assertTrue(desktop_lnk.is_file())
        self.assertTrue(start_lnk.is_file())
        self.assertEqual(desktop_lnk.read_bytes()[:4], b"L\x00\x00\x00")
        self.assertEqual(start_lnk.read_bytes()[:4], b"L\x00\x00\x00")

        for script_name in ("SyeonPet-Uninstall.ps1", "SyeonPet-uninstall.json", "션_삭제하기.cmd"):
            data = (install_dir / script_name).read_bytes()
            self.assertTrue(all(byte < 128 for byte in data), f"{script_name} is not ASCII")
        script_text = (install_dir / "SyeonPet-Uninstall.ps1").read_text(encoding="ascii")
        cmd_text = (install_dir / "션_삭제하기.cmd").read_text(encoding="ascii")
        for forbidden in ("taskkill", "rmdir", "Stop-Process", "Remove-Item -Recurse", "완전히 삭제"):
            self.assertNotIn(forbidden, script_text)
            self.assertNotIn(forbidden, cmd_text)

    def test_preserves_custom_user_config_on_reinstall(self):
        install_dir = self.case_dir / "config-only"
        install_dir.mkdir()
        custom_config = {"display_size": 250, "walk_speed": 123, "custom_sentinel": "preserved_ok"}
        (install_dir / "config.json").write_text(
            json.dumps(custom_config, ensure_ascii=False), encoding="utf-8"
        )

        result = self.run_setup(install_dir)
        self.assertEqual(result.returncode, 0, f"Setup failed: {result.stdout} {result.stderr}")
        reloaded = json.loads((install_dir / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(reloaded.get("walk_speed"), 123)
        self.assertEqual(reloaded.get("display_size"), 250)
        self.assertEqual(reloaded.get("custom_sentinel"), "preserved_ok")

    def test_unrecognized_nonempty_target_is_rejected_unchanged(self):
        for label, with_config in (("user-files", False), ("config-plus-user", True)):
            with self.subTest(kind=label):
                target = self.case_dir / label
                target.mkdir()
                if with_config:
                    (target / "config.json").write_text('{"user": true}', encoding="utf-8")
                (target / "keep.txt").write_text("do not touch", encoding="utf-8")
                (target / "sub").mkdir()
                (target / "sub" / "keep.bin").write_bytes(b"user-data")
                before = _snapshot(target)
                parent_before = sorted(item.name for item in self.case_dir.iterdir())

                result = self.run_setup(target)

                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(_snapshot(target), before)
                self.assertEqual(sorted(item.name for item in self.case_dir.iterdir()), parent_before)

    def test_reinstall_removes_legacy_and_preserves_user_files(self):
        install_dir = self.install_fresh("reinstall")
        custom_config = {"display_size": 222, "custom_sentinel": "keep-config"}
        (install_dir / "config.json").write_text(
            json.dumps(custom_config, ensure_ascii=False), encoding="utf-8"
        )
        (install_dir / "user-note.txt").write_text("user file", encoding="utf-8")
        (install_dir / "my-data").mkdir()
        (install_dir / "my-data" / "keep.bin").write_bytes(b"keep-user-data")

        manifest_path = install_dir / "package-manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        (install_dir / "legacy").mkdir()
        (install_dir / "legacy" / "old.bin").write_bytes(b"legacy")
        (install_dir / "legacy-root.txt").write_text("legacy", encoding="utf-8")
        manifest["files"]["legacy/old.bin"] = _sha256(b"legacy")
        manifest["files"]["legacy-root.txt"] = _sha256(b"legacy")
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
        )

        result = self.run_setup(install_dir)

        self.assertEqual(result.returncode, 0, f"Setup failed: {result.stdout} {result.stderr}")
        self.assertFalse((install_dir / "legacy" / "old.bin").exists())
        self.assertFalse((install_dir / "legacy").exists())
        self.assertFalse((install_dir / "legacy-root.txt").exists())
        self.assertEqual((install_dir / "user-note.txt").read_text(encoding="utf-8"), "user file")
        self.assertEqual((install_dir / "my-data" / "keep.bin").read_bytes(), b"keep-user-data")
        reloaded = json.loads((install_dir / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(reloaded.get("custom_sentinel"), "keep-config")
        self.assertEqual(reloaded.get("display_size"), 222)
        leftovers = [
            item.name for item in self.case_dir.iterdir()
            if ".staging-" in item.name or ".backup-" in item.name
        ]
        self.assertEqual(leftovers, [])

    def test_running_reinstall_is_rejected_without_changes(self):
        install_dir = self.install_fresh("running")
        before = _snapshot(install_dir)
        process = subprocess.Popen(
            [str(install_dir / "pythonw.exe"), "-c", "import time; time.sleep(60)"],
            cwd=install_dir,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            time.sleep(0.8)
            self.assertIsNone(process.poll(), "synthetic pythonw process did not start")
            result = self.run_setup(install_dir, timeout=60)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(_snapshot(install_dir), before)
        finally:
            process.kill()
            process.wait(timeout=10)
        leftovers = [
            item.name for item in self.case_dir.iterdir()
            if ".staging-" in item.name or ".backup-" in item.name
        ]
        self.assertEqual(leftovers, [])

    def test_directory_file_collision_aborts_without_losing_user_files(self):
        install_dir = self.install_fresh("collision")
        conflict = install_dir / "main.py"
        conflict.unlink()
        conflict.mkdir()
        user_file = conflict / "keep.txt"
        user_file.write_text("user data", encoding="utf-8")
        before = _snapshot(install_dir)
        parent_before = sorted(item.name for item in self.case_dir.iterdir())

        result = self.run_setup(install_dir)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(_snapshot(install_dir), before)
        self.assertTrue(user_file.is_file())
        self.assertEqual(user_file.read_text(encoding="utf-8"), "user data")
        leftovers = [
            item.name for item in self.case_dir.iterdir()
            if ".staging-" in item.name or ".backup-" in item.name
        ]
        self.assertEqual(leftovers, [])
        self.assertEqual(sorted(item.name for item in self.case_dir.iterdir()), parent_before)

    def test_existing_missing_or_unstable_version_is_rejected_unchanged(self):
        install_dir = self.install_fresh("version-guard")
        manifest_path = install_dir / "package-manifest.json"
        original = manifest_path.read_bytes()

        missing = json.loads(original)
        missing.pop("version", None)
        unstable = json.loads(original)
        unstable["version"] = self.version + "-beta"
        trailing_newline = json.loads(original)
        trailing_newline["version"] = self.version + "\n"

        for label, document, extra in (
            ("missing", missing, ()),
            ("unstable", unstable, ()),
            ("unstable-override", unstable, ("--allow-downgrade",)),
            ("trailing-newline", trailing_newline, ()),
        ):
            with self.subTest(kind=label):
                manifest_path.write_text(
                    json.dumps(document, ensure_ascii=False), encoding="utf-8"
                )
                before = _snapshot(install_dir)

                result = self.run_setup(install_dir, *extra)

                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(_snapshot(install_dir), before)

        manifest_path.write_bytes(original)

    def test_downgrade_requires_explicit_override(self):
        install_dir = self.install_fresh("downgrade")
        manifest_path = install_dir / "package-manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["version"] = "99.0.0"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        before = _snapshot(install_dir)

        refused = self.run_setup(install_dir)
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(_snapshot(install_dir), before)

        allowed = self.run_setup(install_dir, "--allow-downgrade")
        self.assertEqual(allowed.returncode, 0, f"Setup failed: {allowed.stdout} {allowed.stderr}")
        installed = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(installed["version"], self.version)

    def test_uninstall_removes_only_owned_files_and_preserves_user_data(self):
        install_dir = self.install_fresh("uninstall")
        (install_dir / "user-note.txt").write_text("keep", encoding="utf-8")
        (install_dir / "my-data").mkdir()
        (install_dir / "my-data" / "keep.bin").write_bytes(b"keep")
        for relative in ("gallery/images/a.jpg", "credentials/cred.bin", "updates/state.json"):
            path = install_dir / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"user-data")
        escaped = self.case_dir / "escaped.txt"
        escaped.write_text("outside", encoding="utf-8")
        outside = self.case_dir / "outside.txt"
        outside.write_text("outside", encoding="utf-8")

        uninstall_json = install_dir / "SyeonPet-uninstall.json"
        config = json.loads(uninstall_json.read_text(encoding="utf-8"))
        config["files"] = list(config["files"]) + [
            "../escaped.txt",
            "..\\outside.txt",
            "C:/Windows/win.ini",
            "/absolute",
            "sub/../../escaped.txt",
        ]
        uninstall_json.write_text(json.dumps(config, ensure_ascii=True), encoding="utf-8")
        self.resign_uninstall_config(install_dir)

        key_path = "Software\\SyeonPet-Setup-Test-" + uuid.uuid4().hex
        key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
        try:
            winreg.SetValueEx(
                key, "SyeonPet", 0, winreg.REG_SZ, '"C:\\OtherInstall\\SyeonPet.exe" --minimized'
            )
            winreg.SetValueEx(key, "OtherApp", 0, winreg.REG_SZ, str(install_dir / "SyeonPet.exe"))
        finally:
            winreg.CloseKey(key)
        env = os.environ.copy()
        env["SYEONPET_UNINSTALL_RUN_KEY"] = key_path

        unrelated = subprocess.Popen(
            [str(ROOT / "pythonw.exe"), "-c", "import time; time.sleep(60)"],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            time.sleep(0.5)
            self.assertIsNone(unrelated.poll())

            # The registry value points elsewhere: it must not be removed.
            ps1 = install_dir / "SyeonPet-Uninstall.ps1"
            direct = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
                cwd=install_dir, env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=60,
            )
            self.assertEqual(direct.returncode, 0, f"{direct.stdout} {direct.stderr}")
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
            try:
                self.assertEqual(
                    winreg.QueryValueEx(key, "SyeonPet")[0],
                    '"C:\\OtherInstall\\SyeonPet.exe" --minimized',
                )
                self.assertEqual(
                    winreg.QueryValueEx(key, "OtherApp")[0],
                    str(install_dir / "SyeonPet.exe"),
                )
            finally:
                winreg.CloseKey(key)

            # Point the value at this installation: only the SyeonPet value goes away.
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
            try:
                winreg.SetValueEx(
                    key, "SyeonPet", 0, winreg.REG_SZ, f'"{install_dir / "SyeonPet.exe"}"'
                )
            finally:
                winreg.CloseKey(key)
            cmd = install_dir / "션_삭제하기.cmd"
            removed = subprocess.run(
                ["cmd.exe", "/c", str(cmd)],
                cwd=install_dir, env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=60,
            )
            self.assertEqual(removed.returncode, 0, f"{removed.stdout} {removed.stderr}")

            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
            try:
                with self.assertRaises(FileNotFoundError):
                    winreg.QueryValueEx(key, "SyeonPet")
                self.assertEqual(
                    winreg.QueryValueEx(key, "OtherApp")[0],
                    str(install_dir / "SyeonPet.exe"),
                )
            finally:
                winreg.CloseKey(key)

            self.assertIsNone(unrelated.poll(), "uninstaller touched an unrelated pythonw process")
        finally:
            unrelated.kill()
            unrelated.wait(timeout=10)
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
            except OSError:
                pass

        for removed_name in ("main.py", "SyeonPet.exe", "package-manifest.json", "config.json"):
            self.assertFalse((install_dir / removed_name).exists(), removed_name)
        self.assertEqual((install_dir / "user-note.txt").read_text(encoding="utf-8"), "keep")
        self.assertEqual((install_dir / "my-data" / "keep.bin").read_bytes(), b"keep")
        for relative in ("gallery/images/a.jpg", "credentials/cred.bin", "updates/state.json"):
            self.assertTrue((install_dir / relative).is_file(), relative)
        self.assertTrue(escaped.is_file())
        self.assertTrue(outside.is_file())
        self.assertFalse((self.desktop_dir / "션 데스크탑 펫.lnk").exists())
        self.assertFalse((self.startmenu_dir / "션 데스크탑 펫.lnk").exists())
        self.assertFalse((install_dir / "SyeonPet-Uninstall.ps1").exists())
        self.assertFalse((install_dir / "SyeonPet-uninstall.json").exists())

    def test_uninstall_running_target_is_rejected_without_changes(self):
        install_dir = self.install_fresh("uninstall-running")
        before = _snapshot(install_dir)
        process = subprocess.Popen(
            [str(install_dir / "pythonw.exe"), "-c", "import time; time.sleep(60)"],
            cwd=install_dir,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            time.sleep(0.8)
            self.assertIsNone(process.poll())
            ps1 = install_dir / "SyeonPet-Uninstall.ps1"
            env = os.environ.copy()
            env["SYEONPET_UNINSTALL_RUN_KEY"] = (
                "Software\\SyeonPet-Setup-Test-" + uuid.uuid4().hex
            )
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
                cwd=install_dir, env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=60,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(_snapshot(install_dir), before)
        finally:
            process.kill()
            process.wait(timeout=10)

    def _make_junction(self, link: Path, target: Path) -> None:
        if os.name != "nt":
            self.skipTest("junctions require Windows")
        result = subprocess.run(
            ["cmd.exe", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        if result.returncode != 0 or not os.path.isjunction(link):
            self.skipTest(f"junction creation is not supported: {result.stdout} {result.stderr}")
        self.addCleanup(self._remove_junction, link)

    @staticmethod
    def _remove_junction(link: Path) -> None:
        try:
            if os.path.isjunction(link):
                os.rmdir(link)
            elif os.path.islink(link):
                os.unlink(link)
        except OSError:
            pass

    def make_shortcut(self, path: Path, target: Path) -> None:
        script = self.case_dir / f"make-shortcut-{uuid.uuid4().hex}.ps1"
        script.write_text(
            "param([string]$LinkPath, [string]$TargetPath)\n"
            "$ErrorActionPreference = 'Stop'\n"
            "$shell = New-Object -ComObject WScript.Shell\n"
            "$shortcut = $shell.CreateShortcut($LinkPath)\n"
            "$shortcut.TargetPath = $TargetPath\n"
            "$shortcut.Save()\n",
            encoding="ascii",
        )
        try:
            result = subprocess.run(
                [
                    "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-File", str(script), "-LinkPath", str(path), "-TargetPath", str(target),
                ],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
            self.assertEqual(result.returncode, 0, f"{result.stdout} {result.stderr}")
        finally:
            script.unlink(missing_ok=True)

    def run_uninstaller(self, install_dir: Path) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env["SYEONPET_UNINSTALL_RUN_KEY"] = (
            "Software\\SyeonPet-Setup-Test-" + uuid.uuid4().hex
        )
        ps1 = install_dir / "SyeonPet-Uninstall.ps1"
        return subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
            cwd=install_dir, env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60,
        )

    def resign_uninstall_config(self, install_dir: Path) -> None:
        """Re-sign a deliberately modified test fixture, not production code."""
        config_path = install_dir / "SyeonPet-uninstall.json"
        digest = hashlib.sha256(config_path.read_bytes()).hexdigest()
        script = install_dir / "SyeonPet-Uninstall.ps1"
        text = script.read_text(encoding="ascii")
        marker = "$expectedConfigHash = '"
        start = text.index(marker) + len(marker)
        end = text.index("'", start)
        script.write_text(text[:start] + digest + text[end:], encoding="ascii")

    def test_setup_rejects_reparse_target_without_touching_external_files(self):
        external = self.case_dir / "external-app"
        external.mkdir()
        (external / "SyeonPet.exe").write_bytes(b"")
        (external / "package-manifest.json").write_text(
            json.dumps({"version": self.version, "files": {}}, ensure_ascii=False),
            encoding="utf-8",
        )
        (external / "keep.txt").write_text("keep", encoding="utf-8")
        link = self.case_dir / "linked-app"
        self._make_junction(link, external)
        before = _snapshot(external)

        result = self.run_setup(link)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(_snapshot(external), before)
        self.assertTrue(os.path.isjunction(link))

    def test_uninstall_does_not_follow_parent_junction_outside_root(self):
        install_dir = self.install_fresh("junction-uninstall")
        outside = self.case_dir / "outside-junction"
        outside.mkdir()
        victim = outside / "victim.txt"
        victim.write_text("outside", encoding="utf-8")
        nested = outside / "nested"
        nested.mkdir()
        nested_victim = nested / "victim.txt"
        nested_victim.write_text("nested outside", encoding="utf-8")

        link = install_dir / "escape"
        self._make_junction(link, outside)

        uninstall_json = install_dir / "SyeonPet-uninstall.json"
        config = json.loads(uninstall_json.read_text(encoding="utf-8"))
        config["files"] = list(config["files"]) + [
            "escape/victim.txt",
            "escape/nested/victim.txt",
        ]
        uninstall_json.write_text(json.dumps(config, ensure_ascii=True), encoding="utf-8")
        self.resign_uninstall_config(install_dir)

        env = os.environ.copy()
        env["SYEONPET_UNINSTALL_RUN_KEY"] = (
            "Software\\SyeonPet-Setup-Test-" + uuid.uuid4().hex
        )
        ps1 = install_dir / "SyeonPet-Uninstall.ps1"
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
            cwd=install_dir, env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60,
        )

        self.assertEqual(result.returncode, 0, f"{result.stdout} {result.stderr}")
        self.assertTrue(victim.is_file(), "junction parent allowed an outside delete")
        self.assertEqual(victim.read_text(encoding="utf-8"), "outside")
        self.assertTrue(nested_victim.is_file())
        self.assertFalse((install_dir / "main.py").exists())
        self.assertTrue(os.path.isjunction(link))


    def test_uninstall_preserves_external_txt_and_malicious_shortcut(self):
        install_dir = self.install_fresh("shortcut-guard")
        outside = self.case_dir / "shortcut-outside"
        outside.mkdir()
        external_txt = outside / "user-note.txt"
        external_txt.write_text("keep", encoding="utf-8")
        malicious_target = outside / "evil.exe"
        malicious_target.write_bytes(b"evil")
        malicious_lnk = outside / "malicious.lnk"
        self.make_shortcut(malicious_lnk, malicious_target)
        self.assertTrue(malicious_lnk.is_file())
        app_targeting_lnk = outside / "app-targeting.lnk"
        self.make_shortcut(app_targeting_lnk, install_dir / "SyeonPet.exe")
        self.assertTrue(app_targeting_lnk.is_file())

        uninstall_json = install_dir / "SyeonPet-uninstall.json"
        config = json.loads(uninstall_json.read_text(encoding="utf-8"))
        config["desktop_shortcut"] = str(app_targeting_lnk)
        config["start_shortcut"] = str(malicious_lnk)
        uninstall_json.write_text(json.dumps(config, ensure_ascii=True), encoding="utf-8")
        self.resign_uninstall_config(install_dir)

        result = self.run_uninstaller(install_dir)

        self.assertEqual(result.returncode, 0, f"{result.stdout} {result.stderr}")
        self.assertTrue(external_txt.is_file(), "non-.lnk shortcut path was deleted")
        self.assertEqual(external_txt.read_text(encoding="utf-8"), "keep")
        self.assertTrue(malicious_lnk.is_file(), "foreign-target .lnk was deleted")
        self.assertTrue(malicious_target.is_file())
        self.assertTrue(app_targeting_lnk.is_file(),
                        "an external .lnk was deleted just because it targets the app")

    def test_uninstall_preserves_shortcut_behind_parent_junction(self):
        install_dir = self.install_fresh("shortcut-junction")
        outside = self.case_dir / "shortcut-junction-target"
        outside.mkdir()
        valid_lnk = outside / "valid.lnk"
        self.make_shortcut(valid_lnk, install_dir / "SyeonPet.exe")
        self.assertTrue(valid_lnk.is_file())
        link_dir = self.case_dir / "shortcut-junction-link"
        self._make_junction(link_dir, outside)

        uninstall_json = install_dir / "SyeonPet-uninstall.json"
        config = json.loads(uninstall_json.read_text(encoding="utf-8"))
        config["desktop_shortcut"] = str(link_dir / "valid.lnk")
        config["start_shortcut"] = str(link_dir / "valid.lnk")
        uninstall_json.write_text(json.dumps(config, ensure_ascii=True), encoding="utf-8")
        self.resign_uninstall_config(install_dir)

        result = self.run_uninstaller(install_dir)

        self.assertEqual(result.returncode, 0, f"{result.stdout} {result.stderr}")
        self.assertTrue(valid_lnk.is_file(), "shortcut behind a parent junction was deleted")
        self.assertTrue(os.path.isjunction(link_dir))

    def test_uninstall_refuses_tampered_config_before_any_delete(self):
        install_dir = self.install_fresh("tampered-uninstall")
        main_before = (install_dir / "main.py").read_bytes()
        uninstall_json = install_dir / "SyeonPet-uninstall.json"
        config = json.loads(uninstall_json.read_text(encoding="utf-8"))
        config["desktop_shortcut"] = str(install_dir / "main.py")
        uninstall_json.write_text(json.dumps(config, ensure_ascii=True), encoding="utf-8")

        result = self.run_uninstaller(install_dir)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((install_dir / "main.py").read_bytes(), main_before)
        self.assertTrue(uninstall_json.is_file())

    def test_setup_rejects_parent_junction_without_touching_external_install(self):
        external_parent = self.case_dir / "external-parent"
        external_parent.mkdir()
        external_app = external_parent / "app"
        installed = self.run_setup(external_app)
        self.assertEqual(installed.returncode, 0, f"{installed.stdout} {installed.stderr}")
        link_parent = self.case_dir / "linked-parent"
        self._make_junction(link_parent, external_parent)
        before = _snapshot(external_parent)

        replaced = self.run_setup(link_parent / "app")

        self.assertNotEqual(replaced.returncode, 0)
        self.assertEqual(_snapshot(external_parent), before)
        self.assertTrue(os.path.isjunction(link_parent))

        created = self.run_setup(link_parent / "new-app")

        self.assertNotEqual(created.returncode, 0)
        self.assertEqual(_snapshot(external_parent), before)
        self.assertFalse((external_parent / "new-app").exists())
        leftovers = [
            item.name for item in external_parent.iterdir()
            if ".staging-" in item.name or ".backup-" in item.name
        ]
        self.assertEqual(leftovers, [])

    def test_new_payload_file_collision_with_user_file_aborts_without_loss(self):
        install_dir = self.install_fresh("payload-collision")
        manifest_path = install_dir / "package-manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["files"].pop("main.py", None)
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
        )
        user_file = install_dir / "main.py"
        user_file.write_text("user-owned main.py", encoding="utf-8")
        (install_dir / "config.json").write_text(
            '{"custom_sentinel": "keep"}', encoding="utf-8"
        )
        before = _snapshot(install_dir)
        parent_before = sorted(item.name for item in self.case_dir.iterdir())

        result = self.run_setup(install_dir)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(_snapshot(install_dir), before)
        self.assertEqual(user_file.read_text(encoding="utf-8"), "user-owned main.py")
        leftovers = [
            item.name for item in self.case_dir.iterdir()
            if ".staging-" in item.name or ".backup-" in item.name
        ]
        self.assertEqual(leftovers, [])
        self.assertEqual(sorted(item.name for item in self.case_dir.iterdir()), parent_before)


if __name__ == "__main__":
    unittest.main()
