"""FastAPI 依赖注入

统一提供数据库会话和各服务单例。
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory
from app.core.embedding_client import EmbeddingClient, get_embedding_client
from app.core.enterprise_data_service import (
    EnterpriseDataService,
    get_enterprise_data_service,
)
from app.core.exceptions import TokenError
from app.core.llm_client import LLMClient, get_llm_client
from app.core.security import decode_token
from app.core.vector_store import VectorStore, get_vector_store
from app.models.user import User
from app.services.auth_service import is_blacklisted

# HTTPBearer：auto_error=False 让缺凭证时不自动 422，由 get_current_user 统一返 401。
# /docs 仍会显示锁图标 + Authorize（填 Bearer token）。
_bearer = HTTPBearer(auto_error=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """数据库会话依赖"""
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    """从 Authorization: Bearer <access> 解析当前登录用户。

    无凭证 / 无效 / 过期 / 类型错 / 黑名单 / 用户不存在 → 一律 401
    （带 WWW-Authenticate: Bearer 头）。
    """
    credentials_exception = HTTPException(
        status_code=401,
        detail="令牌无效或已过期",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if creds is None or not creds.credentials:
        raise HTTPException(
            status_code=401,
            detail="未提供身份凭证",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_token(creds.credentials)
    except TokenError:
        raise credentials_exception
    if payload.get("type") != "access":
        raise credentials_exception

    jti = payload.get("jti")
    if jti and await is_blacklisted(jti):
        raise HTTPException(
            status_code=401,
            detail="令牌已失效",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload.get("sub")
    user = await db.get(User, user_id) if user_id else None
    if not user:
        raise credentials_exception
    return user


def get_llm() -> LLMClient:
    return get_llm_client()


def get_embedding() -> EmbeddingClient:
    return get_embedding_client()


def get_vectorstore() -> VectorStore:
    return get_vector_store()


def get_enterprise_data() -> EnterpriseDataService:
    return get_enterprise_data_service()
