"""数据库引擎与会话管理（异步 SQLAlchemy 2.0）

支持 SQLite（aiosqlite）和 PostgreSQL（asyncpg），通过 DATABASE_URL 切换。
PG 时自动启用 pg_trgm 扩展（全文检索/相似度去重用，设计 §11.5）。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import settings

logger = logging.getLogger(__name__)

# 创建异步引擎
# SQLite 需要 check_same_thread=False 以支持多线程访问
connect_args = {}
if settings.DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    connect_args=connect_args,
    pool_pre_ping=True,
)

# 异步会话工厂
async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖：提供数据库会话"""
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db() -> None:
    """初始化数据库（建表 + PG 扩展）

    优先 alembic upgrade head（如果 migrations/ 可用），fallback 到 metadata.create_all。
    PG 时额外创建 pg_trgm 扩展（用于相似度去重，设计 §11.5）。
    """
    # 导入所有模型以确保它们注册到 Base.metadata
    from app.models import Base  # noqa: F401
    from app.models import (  # noqa: F401
        enterprise,
        individual,
        match_result,
        notification,
        policy,
        user,
    )

    async with engine.begin() as conn:
        # PG 专属：启用 pg_trgm 扩展
        if settings.is_postgres:
            try:
                from sqlalchemy import text

                await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
                logger.info("PG 扩展 pg_trgm 已启用")
            except Exception as e:
                logger.warning("启用 pg_trgm 失败（FTS/相似度去重将退化）: %s", e)

        # 默认：metadata.create_all
        # PG 生产环境推荐用 alembic upgrade head（见 migrations/）
        await conn.run_sync(Base.metadata.create_all)
        logger.info("数据库表已就绪（metadata.create_all）")
