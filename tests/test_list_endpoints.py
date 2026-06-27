"""列表端点（企业/个人）测试

覆盖：分页（total + 两页 page_size）、keyword 命中/未命中、空列表、
个人 name=NULL 在 keyword 筛选下的排除语义。

复用 tests/test_match_offline.py 的 httpx + dependency_overrides 套路，
数据直接 session.add 插入（绕开 POST 的工商同步/向量化）。
"""

from __future__ import annotations

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.api.deps import get_db
from app.main import app
from app.models.enterprise import Enterprise
from app.models.individual import Individual
from app.models.user import User
from app.utils.id_gen import gen_enterprise_id, gen_individual_id, gen_user_id


@pytest_asyncio.fixture
async def api_client(seeded):
    """以 seeded 库覆盖 get_db，返回 httpx AsyncClient；用毕清理 overrides。

    dependency_overrides 不清理会污染后续测试（app 是全局单例），
    故 finally 里 clear() + aclose()（同 test_match_offline.py:343-345）。
    """

    async def _override():
        async with seeded.sessionmaker() as s:
            yield s

    app.dependency_overrides[get_db] = _override
    ac = AsyncClient(transport=ASGITransport(app=app), base_url="http://t")
    try:
        yield ac
    finally:
        app.dependency_overrides.clear()
        await ac.aclose()


async def _seed_enterprises(session, names: list[str]) -> list[str]:
    """批量插入企业（含配套 User，满足外键 user_id→users.id），返回 enterprise_id 列表。"""
    ids = []
    for nm in names:
        uid = gen_user_id()
        eid = gen_enterprise_id()
        session.add(
            User(id=uid, name=nm, user_type="enterprise", profile_completeness=60)
        )
        session.add(Enterprise(enterprise_id=eid, user_id=uid, name=nm))
        ids.append(eid)
    await session.commit()
    return ids


async def _seed_individuals(session, names: list[str | None]) -> list[str]:
    """批量插入个人（含配套 User）。names 允许 None 以验证 NULL 语义。"""
    ids = []
    for nm in names:
        uid = gen_user_id()
        iid = gen_individual_id()
        session.add(
            User(
                id=uid,
                name=nm or "匿名",
                user_type="individual",
                profile_completeness=50,
            )
        )
        session.add(Individual(individual_id=iid, user_id=uid, name=nm))
        ids.append(iid)
    await session.commit()
    return ids


# ============================================================
# 企业列表
# ============================================================
async def test_enterprises_empty(seeded, api_client):
    """keyword 不命中 → 空列表结构正确（seeded 自带 1 企业也不命中）。"""
    r = await api_client.get(
        "/api/v1/enterprises", params={"keyword": "___不存在的公司___"}
    )
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 0
    assert body["items"] == []
    assert body["page"] == 1
    assert body["page_size"] == 20


async def test_enterprises_pagination(seeded, api_client):
    """分页：插 3 条（+seeded 1 = 4），page_size=2 分两页且主键不重叠。"""
    async with seeded.sessionmaker() as s:
        await _seed_enterprises(s, ["阿尔法公司", "贝塔公司", "伽马公司"])

    r1 = await api_client.get(
        "/api/v1/enterprises", params={"page": 1, "page_size": 2}
    )
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["total"] == 4
    assert b1["page"] == 1
    assert b1["page_size"] == 2
    assert len(b1["items"]) == 2

    r2 = await api_client.get(
        "/api/v1/enterprises", params={"page": 2, "page_size": 2}
    )
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["total"] == 4
    assert len(b2["items"]) == 2

    # 两页主键集合不重叠（不依赖排序顺序，规避 created_at 并列）
    ids_p1 = {it["enterprise_id"] for it in b1["items"]}
    ids_p2 = {it["enterprise_id"] for it in b2["items"]}
    assert ids_p1.isdisjoint(ids_p2)


async def test_enterprises_keyword(seeded, api_client):
    """keyword 命中/未命中。"""
    async with seeded.sessionmaker() as s:
        await _seed_enterprises(s, ["福州科技有限责任公司", "厦门贸易公司"])

    r_hit = await api_client.get(
        "/api/v1/enterprises", params={"keyword": "福州"}
    )
    assert r_hit.status_code == 200
    b_hit = r_hit.json()
    assert b_hit["total"] == 1
    assert "福州" in b_hit["items"][0]["name"]

    r_miss = await api_client.get("/api/v1/enterprises", params={"keyword": "zzz"})
    assert r_miss.json()["total"] == 0


# ============================================================
# 个人列表
# ============================================================
async def test_individuals_pagination(seeded, api_client):
    """个人分页：插 3 条（+seeded 1 = 4），page_size=2 分两页不重叠。"""
    async with seeded.sessionmaker() as s:
        await _seed_individuals(s, ["张三", "李四", "王五"])

    r1 = await api_client.get(
        "/api/v1/individuals", params={"page": 1, "page_size": 2}
    )
    b1 = r1.json()
    assert b1["total"] == 4
    assert len(b1["items"]) == 2

    r2 = await api_client.get(
        "/api/v1/individuals", params={"page": 2, "page_size": 2}
    )
    assert len(r2.json()["items"]) == 2
    assert {it["individual_id"] for it in b1["items"]}.isdisjoint(
        {it["individual_id"] for it in r2.json()["items"]}
    )


async def test_individuals_keyword(seeded, api_client):
    """个人 keyword 命中。"""
    async with seeded.sessionmaker() as s:
        await _seed_individuals(s, ["赵六", "钱七"])

    r = await api_client.get("/api/v1/individuals", params={"keyword": "赵"})
    assert r.status_code == 200
    b = r.json()
    assert b["total"] == 1
    assert b["items"][0]["name"] == "赵六"


async def test_individuals_keyword_skips_null_name(seeded, api_client):
    """name=NULL 个人：不传 keyword 可见，传 keyword 被自动排除（SQL NULL LIKE 非 true）。"""
    async with seeded.sessionmaker() as s:
        await _seed_individuals(s, [None, "孙九"])

    # 不传 keyword：seeded 1（测试个人）+ None 1 + 孙九 1 = 3
    r_all = await api_client.get("/api/v1/individuals")
    assert r_all.json()["total"] == 3

    # 传 keyword：NULL name 不匹配，只剩「孙九」
    r_kw = await api_client.get("/api/v1/individuals", params={"keyword": "孙"})
    assert r_kw.json()["total"] == 1
    assert r_kw.json()["items"][0]["name"] == "孙九"
