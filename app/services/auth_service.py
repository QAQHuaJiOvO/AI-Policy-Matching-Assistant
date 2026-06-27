"""鉴权服务：注册/登录/刷新/登出 + Redis 黑名单/refresh 存储

Redis 三档降级：
- access 黑名单：**弱依赖**，Redis 不可用时 is_blacklisted 返 False（放行 + warning），
  access 短期内自然过期，鉴权不瘫。
- refresh 存储：**强依赖**，Redis 不可用时 refresh 端点直接 401
  （否则登出后 refresh 仍可换新 access，等于绕过登出）。
- logout：Redis 不可用时 warning 返成功（access 短期自然过期）。

鉴权独立于画像域：直接建 User（仅复用 gen_user_id），不依赖工商数据/向量服务。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.exceptions import (
    InvalidCredentialsError,
    TokenError,
    UserExistsError,
)
from app.core.redis_client import (
    cache_delete,
    cache_json_get,
    cache_json_set,
    is_redis_available,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.user import User
from app.schemas.auth import is_phone
from app.utils.id_gen import gen_user_id

logger = logging.getLogger(__name__)

_BLACKLIST_PREFIX = "auth:blacklist:"
_REFRESH_PREFIX = "auth:refresh:"
_ACCESS_DEFAULT_TTL = int(timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES).total_seconds())
_REFRESH_DEFAULT_TTL = int(timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS).total_seconds())


def _account_filter(account: str):
    """根据 account 构造查询条件（同时匹配 phone / email）"""
    return or_(User.phone == account, User.email == account)


class AuthService:
    """鉴权服务（按请求注入 db）"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def register(self, req) -> tuple[User, str, str]:
        """注册：查重 → 建 User（带 email/password_hash）→ 签 access+refresh → 存 refresh。
        返回 (user, access_token, refresh_token)。
        """
        # 应用层查重（DB 部分唯一索引兜底）
        exists = (
            await self.db.execute(
                select(User).where(
                    or_(User.phone == req.account, User.email == req.account)
                )
            )
        ).scalar_one_or_none()
        if exists:
            raise UserExistsError()

        use_phone = is_phone(req.account)
        user = User(
            id=gen_user_id(),
            name=req.name,
            phone=req.account if use_phone else None,
            email=None if use_phone else req.account,
            region_code=req.region_code,
            user_type=req.user_type,
            profile_completeness=0,
            last_login_at=datetime.now(timezone.utc),
            password_hash=hash_password(req.password),
        )
        self.db.add(user)
        await self.db.flush()

        access, refresh = await self._issue_tokens(user.id)
        return user, access, refresh

    async def login(self, account: str, password: str) -> tuple[User, str, str]:
        """登录：查用户 → 校验密码（不存在/无密码/错密码统一 401 防枚举）→ 签 token → 存 refresh"""
        user = (
            await self.db.execute(select(User).where(_account_filter(account)))
        ).scalar_one_or_none()

        # 统一分支：用户不存在 / 未设密码 / 密码错 → 同一异常（防账号枚举）
        if (
            user is None
            or not user.password_hash
            or not verify_password(password, user.password_hash)
        ):
            raise InvalidCredentialsError()

        user.last_login_at = datetime.now(timezone.utc)
        await self.db.flush()

        access, refresh = await self._issue_tokens(user.id)
        return user, access, refresh

    async def refresh(self, refresh_token: str) -> tuple[User, str, str]:
        """刷新：decode(refresh) → 查 Redis refresh 存储（强依赖）→ rotate → 签新对"""
        payload = decode_token(refresh_token)
        if payload.get("type") != "refresh":
            raise TokenError()

        jti = payload.get("jti")
        user_id = payload.get("sub")
        if not jti or not user_id:
            raise TokenError()

        # refresh 强依赖 Redis：不可用直接拒绝（防止登出后被 refresh 复活）
        if not is_redis_available():
            logger.warning("refresh 失败：Redis 不可用（refresh 强依赖，拒绝续期）")
            raise TokenError()

        stored = await cache_json_get(_REFRESH_PREFIX + jti)
        if not stored or stored.get("user_id") != user_id:
            raise TokenError()

        # rotate：删旧 refresh jti
        await cache_delete(_REFRESH_PREFIX + jti)

        user = await self.db.get(User, user_id)
        if not user:
            raise TokenError()

        access, new_refresh = await self._issue_tokens(user.id)
        return user, access, new_refresh

    async def logout(
        self,
        access_jti: str,
        access_exp: int | None,
        refresh_token: str | None,
    ) -> None:
        """登出：access 加入黑名单（TTL=剩余寿命）+ 撤销 refresh"""
        now = datetime.now(timezone.utc).timestamp()
        if access_exp:
            ttl = max(1, int(access_exp - now))
        else:
            ttl = _ACCESS_DEFAULT_TTL

        ok = await cache_json_set(
            _BLACKLIST_PREFIX + access_jti, {"revoked_at": now}, ttl_seconds=ttl
        )
        if not ok:
            # Redis 不可用：黑名单写不进，access 仍有效到自然过期（弱依赖降级）
            logger.warning("logout：Redis 不可用，access 将自然过期（黑名单未写入）")

        # 撤销 refresh（若提供且可解码）
        if refresh_token:
            try:
                rp = decode_token(refresh_token)
                if rp.get("type") == "refresh" and rp.get("jti"):
                    await cache_delete(_REFRESH_PREFIX + rp["jti"])
            except TokenError:
                pass  # 坏 refresh 忽略

    async def _issue_tokens(self, user_id: str) -> tuple[str, str]:
        """签发 access+refresh，并把 refresh 存 Redis"""
        access, _a_jti = create_access_token(user_id)
        refresh, r_jti = create_refresh_token(user_id)
        # refresh 存 Redis：若不可用则不存（登录仍成功，但后续 refresh 会失败）
        if is_redis_available():
            await cache_json_set(
                _REFRESH_PREFIX + r_jti,
                {"user_id": user_id},
                ttl_seconds=_REFRESH_DEFAULT_TTL,
            )
        else:
            logger.warning(
                "登录/注册：Redis 不可用，refresh token 未持久化（后续刷新将失败）"
            )
        return access, refresh


async def is_blacklisted(jti: str) -> bool:
    """查询 access token 是否在黑名单。Redis 不可用 → 返 False（放行）+ warning。"""
    if not is_redis_available():
        return False
    return bool(await cache_json_get(_BLACKLIST_PREFIX + jti))
