"""预计算离线匹配测试（块 1 + 2 + 3）

- 块1: persist_results 删旧插新
- 块2: daily_full_match 跑通并落库
- 块3: GET /match/user/{user_id} 查库秒回 / 404 引导刷新

复用 conftest 的 ``seeded``（1 企业 + 1 个人 + 2 政策，mock LLM/Embedding +
InMemory 向量，内存 sqlite）。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.models.match_result import MatchResult
from app.models.user import User
from app.services.matcher.match_pipeline import MatchPipeline


def _item(policy_id: str, score: int = 80, **extra) -> dict:
    """构造一个最小合法的匹配结果 item（match_realtime 返回结构的子集）。"""
    base = {
        "policy_id": policy_id,
        "match_score": score,
        "match_level": "high",
        "recommendation": "recommended",
        "condition_analysis": [{"condition": "x", "met": True}],
        "support_summary": "s",
        "risk_notes": ["r"],
        "application_deadline": None,
        "days_remaining": None,
    }
    base.update(extra)
    return base


# ============================================================
# 块1: persist_results
# ============================================================

async def test_persist_results_inserts_and_replaces(seeded):
    """删旧插新：第二批落库后只剩最新批，旧 match_id 消失。"""
    async with seeded.sessionmaker() as db:
        pipeline = MatchPipeline(db=db)
        uid = seeded.individual_user_id
        pid_ind = seeded.policy_ids[0]

        # 第一批：1 条
        n1 = await pipeline.persist_results(
            db, uid, "individual", seeded.individual_id, [_item(pid_ind, 80)]
        )
        await db.commit()
        assert n1 == 1
        old_ids = {
            r.match_id
            for r in (
                await db.execute(
                    select(MatchResult).where(MatchResult.user_id == uid)
                )
            ).scalars().all()
        }

        # 第二批：2 条（覆盖第一条 + 新增企业政策）
        n2 = await pipeline.persist_results(
            db,
            uid,
            "individual",
            seeded.individual_id,
            [_item(pid_ind, 90), _item(seeded.policy_ids[1], 70, match_level="medium")],
        )
        await db.commit()
        assert n2 == 2

        rows = (
            await db.execute(select(MatchResult).where(MatchResult.user_id == uid))
        ).scalars().all()
        assert len(rows) == 2  # 只剩最新批
        assert {r.match_id for r in rows}.isdisjoint(old_ids)  # 旧的没了
        assert {r.policy_id for r in rows} == set(seeded.policy_ids)


async def test_persist_results_empty_items_clears_old(seeded):
    """空 items 也删旧（「最新批次为空」语义）。"""
    async with seeded.sessionmaker() as db:
        pipeline = MatchPipeline(db=db)
        uid = seeded.individual_user_id

        await pipeline.persist_results(
            db, uid, "individual", seeded.individual_id, [_item(seeded.policy_ids[0])]
        )
        await db.commit()

        n = await pipeline.persist_results(
            db, uid, "individual", seeded.individual_id, []
        )
        await db.commit()
        assert n == 0

        rows = (
            await db.execute(select(MatchResult).where(MatchResult.user_id == uid))
        ).scalars().all()
        assert len(rows) == 0


# ============================================================
# 块2: daily_full_match
# ============================================================

async def test_daily_full_match_runs_and_persists(seeded, monkeypatch):
    """daily 任务跑通：活跃用户匹配结果落库（不再因缺 db 参数崩溃）。"""
    import app.core.database as db_mod
    from app.scheduler.match import daily_full_match

    # daily_full_match 用全局 async_session_factory，指向测试库
    monkeypatch.setattr(db_mod, "async_session_factory", seeded.sessionmaker)

    result = await daily_full_match()

    assert result["task"] == "daily_match"
    assert result["total"] >= 1  # seeded: 企业 + 个人 两个活跃用户
    assert result["success"] >= 1
    assert result["matched"] >= 1  # 有落库

    async with seeded.sessionmaker() as db:
        rows = (await db.execute(select(MatchResult))).scalars().all()
        assert len(rows) >= 1


# ============================================================
# 块3: GET /match/user/{user_id}
# ============================================================

async def _client(seeded):
    """构造指向 seeded 库的 httpx AsyncClient（override get_db）。"""
    from httpx import ASGITransport, AsyncClient
    from app.api.deps import get_db
    from app.main import app

    async def _override():
        async with seeded.sessionmaker() as s:
            yield s

    app.dependency_overrides[get_db] = _override
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


async def test_get_match_by_user_no_cache_404(seeded):
    """无缓存 → 404 no_cached_result。"""
    ac = await _client(seeded)
    try:
        r = await ac.get(f"/api/v1/match/user/{seeded.individual_user_id}")
        assert r.status_code == 404
        assert r.json()["detail"]["code"] == "no_cached_result"
    finally:
        from app.main import app
        app.dependency_overrides.clear()
        await ac.aclose()


async def test_get_match_by_user_fresh_200(seeded):
    """有新鲜缓存 → 200，JOIN 来的 policy_title / department 正确。"""
    # 预置企业匹配结果（企业政策 = seeded.policy_ids[1]）
    async with seeded.sessionmaker() as db:
        pipeline = MatchPipeline(db=db)
        await pipeline.persist_results(
            db,
            seeded.enterprise_user_id,
            "enterprise",
            seeded.enterprise_id,
            [_item(seeded.policy_ids[1], 85)],
        )
        await db.commit()

    ac = await _client(seeded)
    try:
        r = await ac.get(f"/api/v1/match/user/{seeded.enterprise_user_id}")
        assert r.status_code == 200
        body = r.json()
        assert body["total"] == 1
        assert body["items"][0]["policy_title"] == "福建省高新技术企业培育扶持办法"
        assert body["items"][0]["department"] == "福建省科技厅"
    finally:
        from app.main import app
        app.dependency_overrides.clear()
        await ac.aclose()


async def test_get_match_by_user_stale_404(seeded):
    """缓存过期（画像 updated_at 晚于结果 created_at）→ 404 stale_result。"""
    async with seeded.sessionmaker() as db:
        pipeline = MatchPipeline(db=db)
        await pipeline.persist_results(
            db,
            seeded.individual_user_id,
            "individual",
            seeded.individual_id,
            [_item(seeded.policy_ids[0], 80)],
        )
        await db.commit()
        # 把画像 updated_at 推到未来，模拟「结果算完后画像又改过」
        user = await db.get(User, seeded.individual_user_id)
        user.updated_at = datetime.utcnow() + timedelta(seconds=10)
        await db.commit()

    ac = await _client(seeded)
    try:
        r = await ac.get(f"/api/v1/match/user/{seeded.individual_user_id}")
        assert r.status_code == 404
        assert r.json()["detail"]["code"] == "stale_result"
    finally:
        from app.main import app
        app.dependency_overrides.clear()
        await ac.aclose()
