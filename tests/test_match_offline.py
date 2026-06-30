"""预计算离线匹配测试（块 1 + 2 + 3）

- 块1: persist_results 删旧插新
- 块2: daily_full_match 跑通并落库
- 块3: GET /match/user/{user_id} 查库秒回 / 404 引导刷新

复用 conftest 的 ``seeded``（1 企业 + 1 个人 + 2 政策，mock LLM/Embedding +
InMemory 向量，内存 sqlite）。
"""

from __future__ import annotations

import asyncio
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


# ============================================================
# 块4: 增量刷新（recalc_user / trigger_recalc / 触发点落库）
# ============================================================

async def test_recalc_user_persists_new_results(seeded, monkeypatch):
    """recalc_user 重算单用户并落库（删旧插新），返回 matched 条数。"""
    import app.core.database as db_mod
    from app.services.matcher.match_pipeline import recalc_user

    monkeypatch.setattr(db_mod, "async_session_factory", seeded.sessionmaker)

    uid = seeded.enterprise_user_id
    r = await recalc_user(uid)
    assert r["error"] is None
    assert r["matched"] >= 1

    async with seeded.sessionmaker() as db:
        rows = (
            await db.execute(
                select(MatchResult).where(MatchResult.user_id == uid)
            )
        ).scalars().all()
        assert len(rows) == r["matched"]


async def test_recalc_user_unknown_user_returns_error(seeded, monkeypatch):
    """不存在的 user_id → 返回 error，不抛异常（调用方按 error 统计）。"""
    import app.core.database as db_mod
    from app.services.matcher.match_pipeline import recalc_user

    monkeypatch.setattr(db_mod, "async_session_factory", seeded.sessionmaker)

    r = await recalc_user("usr_does_not_exist")
    assert r["error"] == "user_not_found"
    assert r["matched"] == 0


async def test_trigger_recalc_dedupes_inflight(seeded, monkeypatch):
    """该用户已在 _RECALCING_USERS → trigger_recalc 跳过，不起任务。"""
    from app.services.matcher import match_pipeline as mp

    uid = seeded.enterprise_user_id
    calls: list[str] = []

    async def fake_recalc(uid_):
        calls.append(uid_)
        return {"user_id": uid_, "matched": 0, "error": None}

    monkeypatch.setattr(mp, "recalc_user", fake_recalc)
    monkeypatch.setattr(mp, "_RECALCING_USERS", {uid})  # 模拟该用户正在重算

    mp.trigger_recalc(uid)  # 应直接 return，不调 fake_recalc
    await asyncio.sleep(0)
    assert calls == []


async def test_trigger_recalc_runs_and_persists(seeded, monkeypatch):
    """trigger_recalc 正常路径：起后台任务重算落库，完成后从 _RECALCING_USERS 移除。"""
    import app.core.database as db_mod
    from app.services.matcher import match_pipeline as mp

    monkeypatch.setattr(db_mod, "async_session_factory", seeded.sessionmaker)
    monkeypatch.setattr(mp, "_RECALCING_USERS", set())

    uid = seeded.enterprise_user_id
    mp.trigger_recalc(uid)
    assert uid in mp._RECALCING_USERS  # 已标记在跑

    # poll 等后台任务完成（recalc_user 跑完会从集合移除）
    for _ in range(300):
        await asyncio.sleep(0.01)
        if uid not in mp._RECALCING_USERS:
            break
    assert uid not in mp._RECALCING_USERS

    async with seeded.sessionmaker() as db:
        rows = (
            await db.execute(
                select(MatchResult).where(MatchResult.user_id == uid)
            )
        ).scalars().all()
        assert len(rows) >= 1


async def test_api_update_enterprise_triggers_recalc(seeded, monkeypatch):
    """PUT /enterprises/{id} 改画像 → 显式 commit + 后台重算落库 → match_results 更新。"""
    import app.core.database as db_mod
    from app.services.matcher import match_pipeline as mp
    from app.api.deps import get_db
    from app.main import app
    from httpx import ASGITransport, AsyncClient

    monkeypatch.setattr(db_mod, "async_session_factory", seeded.sessionmaker)
    monkeypatch.setattr(mp, "_RECALCING_USERS", set())

    async def _override():
        async with seeded.sessionmaker() as s:
            yield s

    app.dependency_overrides[get_db] = _override
    ac = AsyncClient(transport=ASGITransport(app=app), base_url="http://t")
    try:
        # 写接口已加登录保护：给 seeded 企业用户设登录凭证，登录拿 token
        from app.core.security import hash_password
        from app.models.user import User

        async with seeded.sessionmaker() as s:
            u = await s.get(User, seeded.enterprise_user_id)
            u.phone = "13900000001"
            u.password_hash = hash_password("Pass1234")
            await s.commit()
        login_r = await ac.post(
            "/api/v1/auth/login",
            json={"account": "13900000001", "password": "Pass1234"},
        )
        assert login_r.status_code == 200
        token = login_r.json()["access_token"]

        r = await ac.put(
            f"/api/v1/enterprises/{seeded.enterprise_id}",
            json={"revenue_estimate": "5000万-1亿"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 200

        uid = seeded.enterprise_user_id
        # poll 等后台重算完成
        for _ in range(300):
            await asyncio.sleep(0.01)
            if uid not in mp._RECALCING_USERS:
                break
        assert uid not in mp._RECALCING_USERS

        async with seeded.sessionmaker() as db:
            rows = (
                await db.execute(
                    select(MatchResult).where(MatchResult.user_id == uid)
                )
            ).scalars().all()
            assert len(rows) >= 1  # 改画像后落库了新结果
    finally:
        app.dependency_overrides.clear()
        await ac.aclose()


async def test_agent_profile_update_persists(seeded, agent_deps_factory, monkeypatch):
    """Agent 对话更新画像 → profile_update 节点落库新匹配结果。"""
    from app.agent import graph as graph_mod
    from app.agent.graph import run_agent

    # 锁定 intent=profile_update + 让 extract_profile 返回非空字段，
    # 确保走到 update_individual + match_by_user_id + persist_results。
    async def fake_classify(text, llm, history=None):
        return ("profile_update", 1.0)

    async def fake_extract(text, user_type, llm):
        return {"marital_status": "已婚"}

    monkeypatch.setattr(graph_mod, "classify_intent", fake_classify)
    monkeypatch.setattr(graph_mod, "extract_profile", fake_extract)

    async with seeded.sessionmaker() as session:
        deps = agent_deps_factory(session)
        await run_agent(
            deps,
            user_id=seeded.individual_user_id,
            user_type="individual",
            session_id="test-sess",
            message="我刚结婚了",
        )
        await session.commit()  # 模拟 get_db 提交（profile_update 仅 flush）

    async with seeded.sessionmaker() as db:
        rows = (
            await db.execute(
                select(MatchResult).where(
                    MatchResult.user_id == seeded.individual_user_id
                )
            )
        ).scalars().all()
        assert len(rows) >= 1
