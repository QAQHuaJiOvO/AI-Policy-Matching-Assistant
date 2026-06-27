"""daily_crawl 开发环境集成测试（真 httpx + 独立 PG 测试库）

验证修复后 daily_crawl 在真实开发栈下端到端跑通：
- 真 httpx 后端抓 configs/policy_sources.yaml 的真实政府源（不 patch backend）
- 落库到独立测试库 policy_assistant_test（从 .env DATABASE_URL 派生），不碰开发库
- 用独立 session 验证事务真提交（daily_crawl 的 session 关闭后仍能查到 = commit 生效）

标记 @pytest.mark.integration；pytest.ini 默认 addopts=-m "not integration" 排除，
避免每次常规回归都真抓政府站。显式运行：
    pytest -m integration tests/test_daily_crawl_integration.py -v

PG 不可达（docker 未起）或无 PG 配置时 skip，不 fail。
注意：本测试联网真抓政府网站，较慢（~1-3min）；单源失败被 run_all 吞掉不阻塞。
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.models import Base  # noqa: F401（确保所有模型注册到 metadata）
from app.models import (  # noqa: F401
    enterprise,
    individual,
    match_result,
    notification,
    policy,
    user,
)
from app.models.policy import Policy

logger = logging.getLogger(__name__)

_TEST_DBNAME = "policy_assistant_test"


def _read_env_database_url() -> str | None:
    """从项目根 .env 读 DATABASE_URL（绕过 conftest 对 settings 的 sqlite 覆盖）"""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("DATABASE_URL=") and not line.startswith("#"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def _resolve_test_pg_url() -> str | None:
    """测试库连接串：TEST_DATABASE_URL 环境变量 > .env DATABASE_URL 替换 dbname"""
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        return url
    raw = _read_env_database_url()
    if not raw or not raw.startswith("postgresql"):
        return None
    return re.sub(r"/[^/?]+$", f"/{_TEST_DBNAME}", raw)


def _replace_dbname(url: str, new_db: str) -> str:
    return re.sub(r"/[^/?]+$", f"/{new_db}", url)


async def _pg_reachable(pg_url: str) -> bool:
    try:
        eng = create_async_engine(pg_url, pool_pre_ping=True)
        try:
            async with eng.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return True
        finally:
            await eng.dispose()
    except Exception:
        return False


async def _ensure_test_db(test_url: str):
    """建测试库（如不存在）+ create_all 建表 + pg_trgm，返回指向测试库的 engine"""
    # 连 postgres 维护库（autocommit）建库——CREATE DATABASE 不能在事务内
    admin_url = _replace_dbname(test_url, "postgres")
    admin_engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        async with admin_engine.connect() as conn:
            exists = (
                await conn.execute(
                    text("SELECT 1 FROM pg_database WHERE datname = :n"),
                    {"n": _TEST_DBNAME},
                )
            ).scalar()
            if not exists:
                await conn.execute(text(f'CREATE DATABASE "{_TEST_DBNAME}"'))
    finally:
        await admin_engine.dispose()

    engine = create_async_engine(test_url, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        await conn.run_sync(Base.metadata.create_all)
    return engine


@pytest.mark.integration
async def test_daily_crawl_real_httpx_real_pg(monkeypatch):
    test_url = _resolve_test_pg_url()
    if not test_url:
        pytest.skip("无法解析测试 PG URL（未设 TEST_DATABASE_URL 且 .env 无 PG DATABASE_URL）")
    if not await _pg_reachable(_replace_dbname(test_url, "postgres")):
        pytest.skip("PG 不可达（docker compose 未起？）")

    engine = await _ensure_test_db(test_url)
    factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    # 让 daily_crawl 落到独立测试库，绝不碰开发库 policy_assistant
    monkeypatch.setattr("app.core.database.async_session_factory", factory)

    try:
        from app.scheduler.daily_crawl import daily_crawl

        result = await daily_crawl()  # 真 httpx 真抓，落测试库

        # 基本结构完整、无未捕获异常
        assert result["task"] == "daily_crawl"
        assert isinstance(result["count"], int)
        assert isinstance(result["errors"], list)
        assert isinstance(result["sources"], list)

        # commit 链路必须健康：errors 不含「commit 失败」
        assert all("commit 失败" not in e for e in result["errors"]), result["errors"]

        # 核心断言：独立 session 验证事务真提交。
        # daily_crawl 的 session 已关闭；独立 session 仍能查到 == count → 持久化成功
        # （若漏 commit，session 关闭时回滚，这里会查到 0 ≠ count）。
        async with factory() as verify:
            rows = (await verify.execute(select(Policy))).scalars().all()
            assert len(rows) == result["count"]

        if result["count"] == 0:
            logger.warning(
                "集成测试 count=0（真抓政府站 0 新增，可能去重/失败/改版）；"
                "降级为「不崩 + 结构完整 + commit 健康」验证通过"
            )
        else:
            logger.info("集成测试通过：真 httpx 抓到 %d 条并真提交到测试库", result["count"])
    finally:
        # 清理测试库（CASCADE 清掉外键引用表；均在独立测试库内，不影响开发库）
        try:
            async with engine.begin() as conn:
                await conn.execute(text("TRUNCATE TABLE policies CASCADE"))
        finally:
            await engine.dispose()
