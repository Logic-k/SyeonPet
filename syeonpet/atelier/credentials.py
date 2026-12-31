"""Cloudflare connection settings in the existing Windows DPAPI store."""
from __future__ import annotations

from dataclasses import dataclass

from ai_secrets import SecretError, delete_secret, get_secret, set_secret
from .cloudflare import validate_account_id, validate_api_token
from .models import AtelierError

KEY = "atelier:cloudflare"


@dataclass(frozen=True)
class CloudflareCredentials:
    account_id: str
    api_token: str


def load_credentials() -> CloudflareCredentials | None:
    try:
        value = get_secret(KEY)
    except SecretError as exc:
        raise AtelierError("저장된 무료 이미지 연결을 읽지 못했어요. 다시 연결해 주세요.") from exc
    if value is None:
        return None
    if not isinstance(value, dict):
        return None
    try:
        return CloudflareCredentials(validate_account_id(value.get("account_id")),
                                     validate_api_token(value.get("api_token")))
    except AtelierError:
        return None


def save_credentials(account_id: str, api_token: str) -> CloudflareCredentials:
    clean_account = validate_account_id(account_id)
    clean_token = validate_api_token(api_token)
    try:
        set_secret(KEY, {"account_id": clean_account, "api_token": clean_token})
    except SecretError as exc:
        raise AtelierError("연결 정보를 안전하게 저장하지 못했어요. 다시 시도해 주세요.") from exc
    return CloudflareCredentials(clean_account, clean_token)


def clear_credentials() -> None:
    try:
        delete_secret(KEY)
    except SecretError as exc:
        raise AtelierError("저장된 연결 정보를 지우지 못했어요. 잠시 후 다시 시도해 주세요.") from exc
