"""Synthetic tests for the private GitHub release feed; no real network or user data."""
from __future__ import annotations

import hashlib
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

import private_update
import updater_core

TOKEN = "ghp_private_test_token_0123456789abcdef"
KEY = b"k" * 32


def _archive(version="0.3.15"):
    files = {"SyeonPet.exe": b"synthetic launcher", "pythonw.exe": b"synthetic python",
             "main.py": b"synthetic main", "config.json": b"{}", "version.py": b"synthetic version"}
    manifest = {"version": version, "source_commit": "f" * 40,
                "files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        archive.writestr("package-manifest.json", json.dumps(manifest).encode())
    return out.getvalue()


def _manifest(blob, version="0.3.15"):
    return json.dumps({"schema": 1, "platform": "windows-x64", "version": version,
                       "asset": f"SyeonPet-{version}-windows.zip", "size": len(blob),
                       "sha256": hashlib.sha256(blob).hexdigest()},
                      separators=(",", ":")).encode()


def _repo_doc():
    return {"private": True, "full_name": "Logic-k/SyeonPet-Private",
            "html_url": "https://github.com/Logic-k/SyeonPet-Private"}


def _release_doc(version="0.3.15", *, tag=None, draft=False, prerelease=False,
                 html_url=None, asset_id=100):
    names = updater_core._asset_names(version)
    tag = tag or "v" + version
    return {"tag_name": tag, "draft": draft, "prerelease": prerelease,
            "html_url": html_url or private_update._release_page_base() + tag,
            "assets": [{"id": asset_id + index, "name": name, "state": "uploaded",
                        "browser_download_url": "https://evil.example/" + name}
                       for index, name in enumerate(names)]}


class TokenStorageTests(unittest.TestCase):
    def test_token_validation_and_safe_errors(self):
        self.assertEqual(private_update.validate_token("  " + TOKEN + " "), TOKEN)
        for bad in (None, "", "short", "bad token with spaces", "x" * 513,
                    "line\nbreak" + "x" * 30, 123):
            with self.subTest(bad=bad), self.assertRaises(private_update.PrivateUpdateAuthError) as caught:
                private_update.validate_token(bad)
            self.assertNotIn(TOKEN, str(caught.exception))

    def test_load_save_clear_use_secret_store_key_without_echoing(self):
        saved = {}
        with patch.object(private_update, "get_secret", return_value=None):
            self.assertIsNone(private_update.load_token())
        with patch.object(private_update, "set_secret",
                          side_effect=lambda key, value: saved.update({key: value})):
            private_update.save_token(TOKEN)
        self.assertEqual(saved, {"private-update:github": {"token": TOKEN}})
        with patch.object(private_update, "get_secret", return_value={"token": TOKEN}):
            self.assertEqual(private_update.load_token(), TOKEN)
        with patch.object(private_update, "delete_secret") as delete:
            private_update.clear_token()
        delete.assert_called_once_with("private-update:github")

    def test_storage_errors_are_sanitized(self):
        from ai_secrets import SecretError
        with patch.object(private_update, "get_secret", side_effect=SecretError("path " + TOKEN)):
            with self.assertRaises(private_update.PrivateUpdateAuthError) as caught:
                private_update.load_token()
        self.assertNotIn(TOKEN, str(caught.exception))
        with patch.object(private_update, "set_secret", side_effect=SecretError(TOKEN)):
            with self.assertRaises(private_update.PrivateUpdateAuthError) as caught:
                private_update.save_token(TOKEN)
        self.assertNotIn(TOKEN, str(caught.exception))


class ReleaseMetadataTests(unittest.TestCase):
    def test_release_urls_are_derived_from_private_repo_and_asset_ids(self):
        raw = json.dumps(_release_doc()).encode()
        version, assets = private_update._checked_private_release(raw, "0.3.14")
        self.assertEqual(version, "0.3.15")
        for index, name in enumerate(updater_core._asset_names("0.3.15")):
            self.assertEqual(assets[name], f"https://api.github.com/repos/Logic-k/SyeonPet-Private/releases/assets/{100 + index}")
        self.assertIsNone(private_update._checked_private_release(raw, "0.3.15")[0])

    def test_release_rejects_public_url_draft_prerelease_wrong_repo_and_bad_assets(self):
        good = _release_doc()
        bad_docs = []
        for key, value in (
            ("html_url", "https://github.com/Logic-k/SyeonPet/releases/tag/v0.3.15"),
            ("draft", True), ("prerelease", True), ("tag_name", "v0.3.15-beta"),
        ):
            item = json.loads(json.dumps(good))
            item[key] = value
            bad_docs.append(item)
        missing = json.loads(json.dumps(good))
        missing["assets"] = missing["assets"][:2]
        bad_docs.append(missing)
        duplicate = json.loads(json.dumps(good))
        duplicate["assets"][1]["name"] = duplicate["assets"][0]["name"]
        bad_docs.append(duplicate)
        wrong_state = json.loads(json.dumps(good))
        wrong_state["assets"][0]["state"] = "starter"
        bad_docs.append(wrong_state)
        wrong_id = json.loads(json.dumps(good))
        wrong_id["assets"][0]["id"] = True
        bad_docs.append(wrong_id)
        for doc in bad_docs:
            with self.subTest(doc=(doc.get("tag_name"), doc.get("html_url"), len(doc.get("assets", [])))), \
                    self.assertRaises(updater_core.UpdateError):
                private_update._checked_private_release(json.dumps(doc).encode(), "0.3.14")

    def test_repository_must_be_private_and_exact(self):
        raw = json.dumps(_repo_doc()).encode()
        with patch.object(private_update, "_authorized_get", return_value=raw) as get:
            private_update._check_repository(TOKEN)
        get.assert_called_once_with(private_update._api_repo_url(), private_update._MAX_METADATA,
                                    TOKEN, "application/vnd.github+json")
        for key, value in (("private", False), ("full_name", "Logic-k/SyeonPet"),
                           ("html_url", "https://github.com/Logic-k/SyeonPet")):
            doc = _repo_doc()
            doc[key] = value
            with self.subTest(key=key), patch.object(private_update, "_authorized_get",
                                                     return_value=json.dumps(doc).encode()):
                with self.assertRaises(updater_core.UpdateError):
                    private_update._check_repository(TOKEN)


class NetworkAndRedirectTests(unittest.TestCase):
    def test_redirect_strips_bearer_and_rejects_non_github_hosts(self):
        handler = private_update._AssetRedirect()
        request = urllib.request.Request(private_update._api_asset_url(5),
                                         headers={"Authorization": "Bearer " + TOKEN,
                                                  "Accept": "application/octet-stream"})
        redirected = handler.redirect_request(
            request, None, 302, "Found", {}, "https://release-assets.githubusercontent.com/file?sig=abc")
        self.assertNotIn("Authorization", redirected.headers)
        self.assertEqual(redirected.headers["Accept"], "application/octet-stream")
        with self.assertRaises(updater_core.UpdateError):
            handler.redirect_request(request, None, 302, "Found", {},
                                     "https://evil.example/file?sig=abc")

    def test_http_auth_failure_is_auth_error_without_token_leak(self):
        error = urllib.error.HTTPError(private_update._api_repo_url(), 401, "Unauthorized", {}, None)
        opener = Mock()
        opener.open.side_effect = error
        with patch.object(urllib.request, "build_opener", return_value=opener):
            with self.assertRaises(private_update.PrivateUpdateAuthError) as caught:
                private_update._read_url(private_update._api_repo_url(), 1024, TOKEN,
                                         "application/json", 9999999999)
        self.assertNotIn(TOKEN, str(caught.exception))
        sent = opener.open.call_args.args[0]
        self.assertEqual(sent.headers["Authorization"], "Bearer " + TOKEN)

    def test_unapproved_api_url_is_rejected_before_network(self):
        with patch.object(urllib.request, "build_opener",
                          side_effect=AssertionError("network must not start")):
            with self.assertRaises(updater_core.UpdateError):
                private_update._read_url("https://api.github.com/repos/Logic-k/SyeonPet/releases/latest",
                                         1024, TOKEN, "application/json", 9999999999)


class PreparePrivateUpdateTests(unittest.TestCase):
    def test_prepare_verifies_signature_and_stages_private_assets_once(self):
        blob = _archive()
        manifest = _manifest(blob)
        sig = b"s" * 64
        release = json.dumps(_release_doc()).encode()
        zip_name, manifest_name, signature_name = updater_core._asset_names("0.3.15")
        ids = {zip_name: 100, manifest_name: 101, signature_name: 102}
        responses = {
            private_update._api_repo_url(): json.dumps(_repo_doc()).encode(),
            private_update._api_latest_url(): release,
            private_update._api_asset_url(100): blob,
            private_update._api_asset_url(101): manifest,
            private_update._api_asset_url(102): sig,
        }
        calls = []

        def fake_get(url, limit, token, accept, *, total_deadline=20, output=None):
            calls.append((url, token, accept))
            value = responses[url]
            if len(value) > limit:
                raise updater_core.UpdateError("limit")
            if output is not None:
                output.write(value)
                return None
            return value

        with tempfile.TemporaryDirectory(prefix="syeon-private-update-test-") as tmp, \
                patch.object(private_update, "_authorized_get", side_effect=fake_get), \
                patch.object(updater_core, "verify_signature") as verify:
            root = Path(tmp)
            existing = root / "user-data.txt"
            existing.write_text("keep", encoding="utf-8")
            result = private_update.prepare_private_update("0.3.14", root, KEY, TOKEN)
            self.assertEqual(result["status"], "ready")
            stage = root / "versions" / "0.3.15"
            self.assertEqual(Path(result["staged_path"]), stage / "app")
            self.assertEqual(updater_core.verify_staged(stage, KEY, "0.3.14")["version"], "0.3.15")
            self.assertEqual(private_update.prepare_private_update("0.3.14", root, KEY, TOKEN)["status"],
                             "already_ready")
            self.assertGreaterEqual(verify.call_count, 1)
            self.assertTrue(all(call.args[0] == KEY for call in verify.call_args_list))
            self.assertEqual(existing.read_text(encoding="utf-8"), "keep")
            for path in stage.rglob("*"):
                if path.is_file():
                    self.assertNotIn(TOKEN.encode(), path.read_bytes())
            self.assertEqual(updater_core._verify_archive(stage / "archive.zip", json.loads(manifest))["main.py"],
                             hashlib.sha256(b"synthetic main").hexdigest())
            self.assertTrue(all(token == TOKEN for _, token, _ in calls))
            self.assertTrue(calls[0][0] == private_update._api_repo_url())
            self.assertTrue(all("SyeonPet/releases" not in url for url, _, _ in calls))

    def test_network_failure_leaves_existing_data_and_no_partial_stage(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(private_update, "_authorized_get",
                             side_effect=updater_core.UpdateError("synthetic offline")):
            root = Path(tmp)
            with self.assertRaises(updater_core.UpdateError):
                private_update.prepare_private_update("0.3.14", root, KEY, TOKEN)
            self.assertEqual(list(root.iterdir()), [])

    def test_public_key_is_not_used_for_private_signature(self):
        blob = _archive()
        release = json.dumps(_release_doc()).encode()
        zip_name, manifest_name, signature_name = updater_core._asset_names("0.3.15")
        responses = {private_update._api_repo_url(): json.dumps(_repo_doc()).encode(),
                     private_update._api_latest_url(): release,
                     private_update._api_asset_url(100): blob,
                     private_update._api_asset_url(101): _manifest(blob),
                     private_update._api_asset_url(102): b"s" * 64}

        def fake_get(url, limit, token, accept, **kwargs):
            return responses[url]

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(private_update, "_authorized_get", side_effect=fake_get), \
                patch.object(updater_core, "verify_signature", side_effect=updater_core.UpdateError("bad signature")):
            with self.assertRaises(updater_core.UpdateError):
                private_update.prepare_private_update("0.3.14", Path(tmp), KEY, TOKEN)
            self.assertEqual(list(Path(tmp).iterdir()), [])


class TokenDialogTests(unittest.TestCase):
    def test_masked_token_entry_explains_errors_and_saves_only_valid_value(self):
        from PySide6.QtWidgets import QApplication, QDialog, QLineEdit
        from private_update_ui import PrivateUpdateTokenDialog
        app = QApplication.instance() or QApplication([])
        saved = []
        dialog = PrivateUpdateTokenDialog(
            token_loader=lambda: None,
            token_saver=lambda value: saved.append(private_update.validate_token(value)),
            token_clearer=lambda: None)
        try:
            dialog.show()
            app.processEvents()
            self.assertEqual(dialog.token_field.echoMode(), QLineEdit.EchoMode.Password)
            self.assertFalse(dialog.remove_button.isHidden())
            dialog.token_field.setText("bad token")
            dialog.save_button.click()
            app.processEvents()
            self.assertEqual(saved, [])
            self.assertEqual(dialog.result(), 0)
            self.assertFalse(dialog.error_label.isHidden())
            self.assertIn("토큰", dialog.error_label.text())
            self.assertEqual(dialog.token_field.text(), "bad token")
            dialog.token_field.setText(TOKEN)
            dialog.save_button.click()
            app.processEvents()
            self.assertEqual(saved, [TOKEN])
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            self.assertEqual(dialog.token_field.text(), "")
        finally:
            dialog.close()
            dialog.deleteLater()
            app.processEvents()

    def test_saved_token_can_be_removed_from_dialog(self):
        from PySide6.QtWidgets import QApplication
        from private_update_ui import PrivateUpdateTokenDialog
        app = QApplication.instance() or QApplication([])
        cleared = []
        dialog = PrivateUpdateTokenDialog(
            token_loader=lambda: TOKEN,
            token_saver=lambda value: None,
            token_clearer=lambda: cleared.append(True))
        try:
            dialog.show()
            app.processEvents()
            self.assertFalse(dialog.remove_button.isHidden())
            self.assertFalse(dialog.existing_label.isHidden())
            dialog.remove_button.click()
            app.processEvents()
            self.assertEqual(cleared, [True])
            self.assertTrue(dialog.remove_button.isHidden())
            self.assertIn("지웠", dialog.error_label.text())
            self.assertEqual(dialog.result(), 0)
        finally:
            dialog.close()
            dialog.deleteLater()
            app.processEvents()

    def test_unreadable_saved_token_still_offers_remove_recovery(self):
        from PySide6.QtWidgets import QApplication
        from private_update_ui import PrivateUpdateTokenDialog
        app = QApplication.instance() or QApplication([])
        cleared = []

        def broken_loader():
            raise private_update.PrivateUpdateAuthError("DPAPI read failed")

        dialog = PrivateUpdateTokenDialog(
            token_loader=broken_loader,
            token_saver=lambda value: None,
            token_clearer=lambda: cleared.append(True))
        try:
            dialog.show()
            app.processEvents()
            self.assertFalse(dialog.remove_button.isHidden())
            self.assertFalse(dialog.error_label.isHidden())
            self.assertIn("삭제", dialog.error_label.text())
            dialog.remove_button.click()
            app.processEvents()
            self.assertEqual(cleared, [True])
            self.assertIn("지웠", dialog.error_label.text())
        finally:
            dialog.close()
            dialog.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
