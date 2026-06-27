"""密码哈希与 JWT 工具（纯函数）

- 密码：bcrypt 直连（rounds=12），绕开 passlib 对 bcrypt≥4.1 的兼容告警
- JWT：PyJWT，HS256，claims = {sub: user_id, jti, type: access|refresh, exp, iat}
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from app.config import settings
from app.core.exceptions import TokenError

_BCRYPT_ROUNDS = 12


# ---- 密码哈希 ----


def hash_password(plain: str) -> str:
    """明文密码 → bcrypt 哈希字符串"""
    salt = bcrypt.gensalt(rounds=_BCRYPT_ROUNDS)
    return bcrypt.hashpw(plain.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain: str, hashed: str | None) -> bool:
    """校验明文与哈希是否匹配。hashed 为空或格式错一律返回 False（不抛异常）。"""
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


# ---- JWT ----


def _create_token(user_id: str, token_type: str, expires_delta: timedelta) -> tuple[str, str]:
    """签发单个 token，返回 (token, jti)"""
    now = datetime.now(timezone.utc)
    jti = uuid.uuid4().hex
    payload: dict[str, Any] = {
        "sub": user_id,
        "jti": jti,
        "type": token_type,  # "access" | "refresh"
        "iat": now,
        "exp": now + expires_delta,
    }
    token = jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
    return token, jti


def create_access_token(user_id: str) -> tuple[str, str]:
    """签发 access token，返回 (token, jti)"""
    return _create_token(
        user_id, "access", timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )


def create_refresh_token(user_id: str) -> tuple[str, str]:
    """签发 refresh token，返回 (token, jti)"""
    return _create_token(
        user_id, "refresh", timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    )


def decode_token(token: str) -> dict[str, Any]:
    """解码并校验签名/过期。失败抛 TokenError（统一消息，不泄露细节）。"""
    try:
        return jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
    except jwt.PyJWTError:
        raise TokenError()
