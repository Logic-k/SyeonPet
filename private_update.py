"""Signed automatic updates from a private GitHub release repository.

This channel is independent from the public SyeonPet repository. It uses a
separate pinned Ed25519 verification key and an exact private ``owner/repo``
endpoint. A user GitHub token is read from Windows DPAPI and sent only as an
HTTP Authorization header over HTTPS; it never appears in update metadata,
staged files, errors, or logs.
"""
from __future__ import annotations

import os
import queue
import re
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import quote, urlsplit

from ai_secrets import SecretError, delete_secret, get_secret, set_secret
import updater_core
from version import PRIVATE_UPDATE_OWNER, PRIVATE_UPDATE_REPO

UpdateError = updater_core.UpdateError


class PrivateUpdateAuthError(UpdateError):
    """The user must enter or replace a GitHub token for the private feed."""


_SECRET_KEY = "private-update:github"
_TOKEN_RE = re.compile(r"[A-Za-z0-9_.-]{20,512}\Z")
_NAME_RE = re.compile(r"[A-Za-z0-9-]{1,100}\Z")
_API_HOST = "api.github.com"
_ASSET_HOSTS = {"github.com", "release-assets.githubusercontent.com",
                "objects.githubusercontent.com"}
_API_TIMEOUT_SECONDS = 20
_DOWNLOAD_DEADLINE = 300
_MAX_METADATA = 1024 * 1024
_network_lock = threading.Lock()


def validate_token(value: object) -> str:
    """Validate an opaque GitHub access token without ever echoing it."""
    if not isinstance(value, str):
        raise PrivateUpdateAuthError("비공개 업데이트 토큰을 입력해 주세요.")
    token = value.strip()
    if not _TOKEN_RE.fullmatch(token):
        raise PrivateUpdateAuthError("비공개 업데이트 토큰 형식을 확인해 주세요.")
    return token


def load_token() -> str | None:
    """Return this Windows user's saved token, or None when not connected."""
    try:
        value = get_secret(_SECRET_KEY)
    except SecretError as exc:
        raise PrivateUpdateAuthError(
            "저장된 비공개 업데이트 토큰을 읽지 못했어요. 토큰을 다시 입력해 주세요.") from exc
    if value is None:
        return None
    if not isinstance(value, dict):
        raise PrivateUpdateAuthError(
            "저장된 비공개 업데이트 토큰을 확인하지 못했어요. 토큰을 다시 입력해 주세요.")
    token = value.get("token")
    if token is None:
        return None
    return validate_token(token)


def save_token(value: str) -> None:
    token = validate_token(value)
    try:
        set_secret(_SECRET_KEY, {"token": token})
    except SecretError as exc:
        raise PrivateUpdateAuthError(
            "비공개 업데이트 토큰을 안전하게 저장하지 못했어요. 다시 시도해 주세요.") from exc


def clear_token() -> None:
    try:
        delete_secret(_SECRET_KEY)
    except SecretError as exc:
        raise PrivateUpdateAuthError(
            "저장된 비공개 업데이트 토큰을 지우지 못했어요. 다시 시도해 주세요.") from exc


def _repo_slug() -> str:
    owner, repo = PRIVATE_UPDATE_OWNER, PRIVATE_UPDATE_REPO
    if not isinstance(owner, str) or not _NAME_RE.fullmatch(owner):
        raise UpdateError("비공개 업데이트 저장소 이름을 확인할 수 없습니다.")
    if not isinstance(repo, str) or not _NAME_RE.fullmatch(repo):
        raise UpdateError("비공개 업데이트 저장소 이름을 확인할 수 없습니다.")
    return owner + "/" + repo


def _api_repo_url() -> str:
    return "https://api.github.com/repos/" + _repo_slug()


def _api_latest_url() -> str:
    return _api_repo_url() + "/releases/latest"


def _api_asset_url(asset_id: int) -> str:
    return _api_repo_url() + "/releases/assets/" + str(asset_id)


def _release_page_base() -> str:
    return "https://github.com/" + _repo_slug() + "/releases/tag/"


def _is_safe_asset_redirect(url: str) -> bool:
    try:
        value = urlsplit(url)
        return (value.scheme == "https" and value.hostname in _ASSET_HOSTS
                and value.port in (None, 443) and not value.username
                and not value.password and not value.fragment)
    except (ValueError, TypeError):
        return False


class _AssetRedirect(urllib.request.HTTPRedirectHandler):
    """Follow only GitHub-owned asset hosts and never forward the bearer token."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _is_safe_asset_redirect(newurl):
            raise UpdateError("비공개 업데이트 다운로드 주소를 확인할 수 없습니다.")
        # The API redirects to a pre-signed asset URL. Do not reuse the user's
        # Authorization header across that redirect.
        clean_headers = {key: value for key, value in req.headers.items()
                         if key.lower() not in ("authorization", "content-length", "content-type")}
        return urllib.request.Request(
            newurl, headers=clean_headers, origin_req_host=req.origin_req_host,
            unverifiable=True)


def _valid_api_url(url: str) -> bool:
    if url in (_api_repo_url(), _api_latest_url()):
        return True
    prefix = _api_repo_url() + "/releases/assets/"
    return url.startswith(prefix) and url[len(prefix):].isdigit()


def _read_url(url: str, limit: int, token: str, accept: str, deadline: float) -> bytes:
    if not _valid_api_url(url):
        raise UpdateError("비공개 업데이트 주소를 확인할 수 없습니다.")
    headers = {"User-Agent": "SyeonPet-private-updater/1",
               "Accept": accept, "X-GitHub-Api-Version": "2022-11-28",
               "Authorization": "Bearer " + token}
    request = urllib.request.Request(url, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _AssetRedirect())
    buf = bytearray()
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise UpdateError("비공개 업데이트 다운로드 시간이 초과되었어요.")
    socket_timeout = max(1.0, min(float(_API_TIMEOUT_SECONDS), remaining))
    try:
        with opener.open(request, timeout=socket_timeout) as response:
            while True:
                if time.monotonic() > deadline:
                    raise UpdateError("비공개 업데이트 다운로드 시간이 초과되었어요.")
                # read1 performs at most one socket receive, so a trickle peer
                # cannot keep this network worker busy inside one read call.
                read = getattr(response, "read1", response.read)
                chunk = read(min(65536, limit + 1 - len(buf)))
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > limit:
                    raise UpdateError("비공개 업데이트 파일의 크기가 허용 범위를 벗어났어요.")
    except UpdateError:
        raise
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise PrivateUpdateAuthError(
                "비공개 업데이트 토큰을 확인해 주세요. 비공개 저장소를 읽을 권한이 필요해요.") from exc
        if exc.code == 404:
            raise UpdateError(
                "비공개 업데이트 저장소 또는 릴리스 정보를 찾지 못했어요. 저장소 이름과 권한을 확인해 주세요.") from exc
        raise UpdateError("비공개 업데이트 서버가 요청을 처리하지 못했어요. 잠시 후 다시 시도해 주세요.") from exc
    except (OSError, urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise UpdateError("비공개 업데이트에 연결하지 못했어요. 인터넷 연결과 저장소 권한을 확인해 주세요.") from exc
    return bytes(buf)


def _authorized_get(url: str, limit: int, token: str, accept: str, *,
                    total_deadline: int = _API_TIMEOUT_SECONDS, output=None):
    """Run network work on a bounded daemon worker; never write late output."""
    if not _network_lock.acquire(blocking=False):
        raise UpdateError("비공개 업데이트 연결을 확인 중이에요. 잠시 후 다시 시도해 주세요.")
    result: queue.Queue = queue.Queue(maxsize=1)
    deadline = time.monotonic() + total_deadline

    def work():
        try:
            try:
                data = _read_url(url, limit, token, accept, deadline)
                outcome = (data, None)
            except UpdateError as exc:
                outcome = (None, exc)
            except Exception:
                outcome = (None, UpdateError(
                    "비공개 업데이트를 내려받지 못했어요. 잠시 후 다시 시도해 주세요."))
            result.put(outcome)
        finally:
            _network_lock.release()

    try:
        threading.Thread(target=work, daemon=True, name="syeon-private-update").start()
    except Exception as exc:
        _network_lock.release()
        raise UpdateError("비공개 업데이트 연결을 시작하지 못했어요.") from exc
    try:
        data, error = result.get(timeout=total_deadline + 2)
    except queue.Empty as exc:
        raise UpdateError("비공개 업데이트 연결 시간이 초과되었어요. 잠시 후 다시 시도해 주세요.") from exc
    if error is not None:
        raise error
    if output is not None:
        output.write(data)
        return None
    return data


def _check_repository(token: str) -> None:
    raw = _authorized_get(_api_repo_url(), _MAX_METADATA, token,
                          "application/vnd.github+json")
    doc = updater_core._json_object(raw, _MAX_METADATA)
    slug = _repo_slug()
    if (doc.get("private") is not True or doc.get("full_name") != slug
            or doc.get("html_url") != "https://github.com/" + slug):
        raise UpdateError(
            "비공개 업데이트 저장소가 비공개 상태인지 확인하지 못했어요. 자동 업데이트를 중단했어요.")


def _checked_private_release(raw: bytes, current_version: str) -> tuple[str | None, dict]:
    current = updater_core._version(current_version)
    doc = updater_core._json_object(raw, _MAX_METADATA)
    tag = doc.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise UpdateError("비공개 업데이트 릴리스 버전 정보를 확인할 수 없어요.")
    version = tag[1:]
    parsed = updater_core._version(version)
    expected_url = _release_page_base() + quote(tag, safe="")
    if (doc.get("draft") is not False or doc.get("prerelease") is not False
            or doc.get("html_url") != expected_url):
        raise UpdateError("비공개 안정 릴리스 정보를 확인할 수 없어요.")
    if parsed <= current:
        return None, {}
    expected = updater_core._asset_names(version)
    assets = doc.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("비공개 자동 업데이트 파일이 없습니다.")
    found: dict[str, str] = {}
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = asset.get("name")
        if name not in expected:
            continue
        asset_id = asset.get("id")
        if (name in found or asset.get("state") != "uploaded"
                or type(asset_id) is not int or not 0 < asset_id < 10 ** 20):
            raise UpdateError("비공개 상세 업데이트 파일 정보를 확인할 수 없어요.")
        found[name] = _api_asset_url(asset_id)
    if set(found) != set(expected):
        raise UpdateError("이 버전에는 서명된 비공개 자동 업데이트 파일이 없습니다. 기존 버전을 계속 사용해 주세요.")
    return version, found


def prepare_private_update(current_version: str, state_dir: Path | str,
                           public_key: bytes, token: str) -> dict:
    """Fetch, verify, and stage one signed private release without applying it."""
    clean = validate_token(token)
    try:
        return _prepare_private_update(current_version, state_dir, public_key, clean)
    except OSError as exc:
        raise UpdateError(
            "비공개 업데이트 파일을 준비하지 못했어요. 저장 공간과 폴더 경로를 확인해 주세요. 기존 버전은 유지됩니다.") from exc


def _prepare_private_update(current_version: str, state_dir: Path | str,
                            public_key: bytes, token: str) -> dict:
    _check_repository(token)
    release_raw = _authorized_get(_api_latest_url(), _MAX_METADATA, token,
                                  "application/vnd.github+json")
    version, assets = _checked_private_release(release_raw, current_version)
    if version is None:
        return {"status": "current", "version": current_version, "staged_path": ""}
    zip_name, manifest_name, signature_name = updater_core._asset_names(version)
    raw = _authorized_get(assets[manifest_name], updater_core._MAX_MANIFEST, token,
                          "application/octet-stream")
    signature = _authorized_get(assets[signature_name], 64, token,
                                "application/octet-stream")
    doc = updater_core.parse_signed_manifest(raw, signature, public_key, version)
    base = Path(state_dir)
    for parent in (base, *base.parents):
        if parent.exists() and updater_core._is_link(parent):
            raise UpdateError("업데이트 저장 경로에 링크를 사용할 수 없습니다.")
    versions = base / "versions"
    versions.mkdir(parents=True, exist_ok=True)
    if updater_core._is_link(versions):
        raise UpdateError("업데이트 저장 경로에 링크를 사용할 수 없습니다.")
    final = versions / version
    if os.path.lexists(final):
        updater_core.verify_staged(final, public_key, current_version)
        return {"status": "already_ready", "version": version,
                "staged_path": str(final / "app")}
    temporary = Path(tempfile.mkdtemp(prefix=".p-", dir=base))
    try:
        staged = temporary / version
        staged.mkdir()
        (staged / "manifest.json").write_bytes(raw)
        (staged / "manifest.sig").write_bytes(signature)
        archive_path = staged / "archive.zip"
        with archive_path.open("xb") as output:
            _authorized_get(assets[zip_name], doc["size"], token,
                            "application/octet-stream", total_deadline=_DOWNLOAD_DEADLINE,
                            output=output)
        updater_core._verify_archive(archive_path, doc)
        app = staged / "app"
        app.mkdir()
        with zipfile.ZipFile(archive_path) as archive:
            for name, info in updater_core._archive_entries(archive).items():
                target = app.joinpath(*name.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as src, target.open("xb") as dest:
                    shutil.copyfileobj(src, dest, length=65536)
        updater_core.verify_staged(staged, public_key, current_version)
        try:
            staged.rename(final)
        except OSError as exc:
            raise UpdateError("업데이트 준비 중 다른 작업이 진행되었습니다. 다시 확인해 주세요.") from exc
        return {"status": "ready", "version": version, "staged_path": str(final / "app")}
    finally:
        shutil.rmtree(temporary, ignore_errors=True)
