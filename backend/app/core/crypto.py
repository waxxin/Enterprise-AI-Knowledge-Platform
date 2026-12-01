"""敏感配置加密（知识源凭证）。

使用 Fernet（AES-128-CBC + HMAC），密钥由 SECRET_KEY 派生。
禁止将明文凭证写入日志、响应或前端。
"""
from __future__ import annotations

import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.exceptions import AppError


@lru_cache
def _fernet() -> Fernet:
    key = hashlib.sha256(get_settings().SECRET_KEY.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_secret(value: str) -> str:
    if not value:
        return ""
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str) -> str:
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise AppError("凭证解密失败，请重新配置知识源") from exc


def mask_secret(value: str, keep: int = 3) -> str:
    """响应脱敏：仅保留尾部若干位。"""
    if not value:
        return ""
    if len(value) <= keep:
        return "*" * len(value)
    return "*" * (len(value) - keep) + value[-keep:]
