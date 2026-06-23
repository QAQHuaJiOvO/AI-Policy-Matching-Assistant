"""FastAPI 依赖注入

统一提供数据库会话和各服务单例。
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory
from app.core.embedding_client import EmbeddingClient, get_embedding_client
from app.core.enterprise_data_service import (
    EnterpriseDataService,
    get_enterprise_data_service,
)
from app.core.llm_client import LLMClient, get_llm_client
from app.core.vector_store import VectorStore, get_vector_store


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """数据库会话依赖"""
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def get_llm() -> LLMClient:
    return get_llm_client()


def get_embedding() -> EmbeddingClient:
    return get_embedding_client()


def get_vectorstore() -> VectorStore:
    return get_vector_store()


def get_enterprise_data() -> EnterpriseDataService:
    return get_enterprise_data_service()
