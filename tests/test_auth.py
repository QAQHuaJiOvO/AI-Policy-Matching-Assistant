"""鉴权端点测试

覆盖：注册（phone/email/查重/校验）、登录（成功/密码错/不存在/无密码存量）、
/auth/me（有/无/坏 token）、登出黑名单（memory 降级放行 vs fake Redis 真失效）、
refresh（memory 强依赖 401 vs fake Redis 成功+rotate）。

复用 test_list_endpoints.py 的 httpx + dependency_overrides 套路。
Redis 可测性：默认 CACHE_BACKEND=memory（is_redis_available=False）；
黑名单/refresh「真失效」用 fake_redis fixture（monkeypatch 注入内存 dict）。
"""

from __future__ import annotations

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.api.deps import get_db
from app.main import app
from app.models.user import User
from app.utils.id_gen import gen_user_id

PWD = "Pass1234"  # ≥ PASSWORD_MIN_LENGTH(8)


@pytest_asyncio.fixture
async def api_client(seeded):
    """以 seeded 库覆盖 get_db，返回 httpx AsyncClient；用毕清理 overrides。"""

    async def _override():
        async with seeded.sessionmaker() as s:
            try:
                yield s
                await s.commit()
            except Exception:
                await s.rollback()
                raise

    app.dependency_overrides[get_db] = _override
    ac = AsyncClient(transport=ASGITransport(app=app), base_url="http://t")
    try:
        yield ac
    finally:
        app.dependency_overrides.clear()
        await ac.aclose()


@pytest_asyncio.fixture
async def fake_redis(monkeypatch):
    """伪造 Redis：内存 dict 替代 cache_json_*，is_redis_available 返 True。

    monkeypatch 替换 auth_service 模块内的引用，使 is_blacklisted/refresh/logout
    走内存存储，从而可验证「真失效」路径。
    """
    import app.services.auth_service as svc

    store: dict[str, object] = {}

    async def _set(key, value, ttl_seconds=None):
        store[key] = value
        return True

    async def _get(key, ttl_aware=False):
        return store.get(key)

    async def _delete(key):
        store.pop(key, None)
        return True

    monkeypatch.setattr(svc, "cache_json_set", _set)
    monkeypatch.setattr(svc, "cache_json_get", _get)
    monkeypatch.setattr(svc, "cache_delete", _delete)
    monkeypatch.setattr(svc, "is_redis_available", lambda: True)
    return store


def _auth(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


# ============================================================
# 注册
# ============================================================
async def test_register_phone(seeded, api_client):
    r = await api_client.post(
        "/api/v1/auth/register",
        json={"account": "13800138000", "password": PWD, "name": "张三", "user_type": "individual"},
    )
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["token_type"] == "bearer"
    assert b["access_token"] and b["refresh_token"]
    assert b["user"]["phone"] == "13800138000"
    assert b["user"]["email"] is None


async def test_register_email(seeded, api_client):
    r = await api_client.post(
        "/api/v1/auth/register",
        json={"account": "a@example.com", "password": PWD},
    )
    assert r.status_code == 200
    b = r.json()
    assert b["user"]["email"] == "a@example.com"
    assert b["user"]["phone"] is None
    assert b["user"]["user_type"] == "individual"  # 默认


async def test_register_duplicate(seeded, api_client):
    await api_client.post(
        "/api/v1/auth/register", json={"account": "13900139000", "password": PWD}
    )
    r = await api_client.post(
        "/api/v1/auth/register", json={"account": "13900139000", "password": "Other1234"}
    )
    assert r.status_code == 409


async def test_register_invalid_account(seeded, api_client):
    r = await api_client.post(
        "/api/v1/auth/register", json={"account": "not-valid", "password": PWD}
    )
    assert r.status_code == 422


async def test_register_short_password(seeded, api_client):
    r = await api_client.post(
        "/api/v1/auth/register", json={"account": "13700137000", "password": "123"}
    )
    assert r.status_code == 422


# ============================================================
# 登录
# ============================================================
async def test_login_success(seeded, api_client):
    await api_client.post(
        "/api/v1/auth/register", json={"account": "13800138001", "password": PWD}
    )
    r = await api_client.post(
        "/api/v1/auth/login", json={"account": "13800138001", "password": PWD}
    )
    assert r.status_code == 200
    assert r.json()["access_token"]


async def test_login_wrong_password(seeded, api_client):
    await api_client.post(
        "/api/v1/auth/register", json={"account": "13800138002", "password": PWD}
    )
    r = await api_client.post(
        "/api/v1/auth/login", json={"account": "13800138002", "password": "wrongpwd"}
    )
    assert r.status_code == 401


async def test_login_nonexistent(seeded, api_client):
    r = await api_client.post(
        "/api/v1/auth/login", json={"account": "13800000000", "password": PWD}
    )
    assert r.status_code == 401


async def test_login_user_without_password(seeded, api_client):
    """存量无密码用户（password_hash=NULL）登录 → 401"""
    async with seeded.sessionmaker() as s:
        s.add(
            User(
                id=gen_user_id(),
                name="无密码用户",
                phone="13800138888",
                user_type="individual",
            )
        )
        await s.commit()
    r = await api_client.post(
        "/api/v1/auth/login", json={"account": "13800138888", "password": PWD}
    )
    assert r.status_code == 401


# ============================================================
# /auth/me
# ============================================================
async def test_me_without_token(seeded, api_client):
    r = await api_client.get("/api/v1/auth/me")
    assert r.status_code == 401


async def test_me_bad_token(seeded, api_client):
    r = await api_client.get("/api/v1/auth/me", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401


async def test_me_with_token(seeded, api_client):
    reg = await api_client.post(
        "/api/v1/auth/register", json={"account": "13800138003", "password": PWD}
    )
    token = reg.json()["access_token"]
    r = await api_client.get("/api/v1/auth/me", headers=_auth(token))
    assert r.status_code == 200
    assert r.json()["phone"] == "13800138003"


# ============================================================
# 登出黑名单（降级 vs 真失效）
# ============================================================
async def test_logout_memory_mode_passthrough(seeded, api_client):
    """memory 模式（Redis 不可用）：黑名单写不进，logout 后 access 仍可用（弱依赖降级）"""
    token = (
        await api_client.post(
            "/api/v1/auth/register", json={"account": "13800138004", "password": PWD}
        )
    ).json()["access_token"]
    lo = await api_client.post("/api/v1/auth/logout", headers=_auth(token))
    assert lo.status_code == 200
    r = await api_client.get("/api/v1/auth/me", headers=_auth(token))
    assert r.status_code == 200  # 降级放行


async def test_logout_blacklist_with_fake_redis(seeded, api_client, fake_redis):
    """fake Redis：logout 后 access 进黑名单 → /me 401"""
    token = (
        await api_client.post(
            "/api/v1/auth/register", json={"account": "13800138005", "password": PWD}
        )
    ).json()["access_token"]
    lo = await api_client.post("/api/v1/auth/logout", headers=_auth(token))
    assert lo.status_code == 200
    r = await api_client.get("/api/v1/auth/me", headers=_auth(token))
    assert r.status_code == 401


# ============================================================
# refresh（强依赖：memory 401 vs fake Redis 成功+rotate）
# ============================================================
async def test_refresh_memory_mode_rejected(seeded, api_client):
    """memory 模式：refresh 强依赖 Redis → 401"""
    rt = (
        await api_client.post(
            "/api/v1/auth/register", json={"account": "13800138006", "password": PWD}
        )
    ).json()["refresh_token"]
    r = await api_client.post("/api/v1/auth/refresh", json={"refresh_token": rt})
    assert r.status_code == 401


async def test_refresh_success_and_rotate(seeded, api_client, fake_redis):
    """fake Redis：refresh 成功，旧 refresh rotate 后失效"""
    rt = (
        await api_client.post(
            "/api/v1/auth/register", json={"account": "13800138007", "password": PWD}
        )
    ).json()["refresh_token"]
    r = await api_client.post("/api/v1/auth/refresh", json={"refresh_token": rt})
    assert r.status_code == 200
    new_access = r.json()["access_token"]
    me = await api_client.get("/api/v1/auth/me", headers=_auth(new_access))
    assert me.status_code == 200
    # 旧 refresh rotate 后失效
    r2 = await api_client.post("/api/v1/auth/refresh", json={"refresh_token": rt})
    assert r2.status_code == 401


# ============================================================
# 写接口保护（未登录 401 / 归属 403 / 旧 register 410）
# ============================================================
async def test_legacy_register_gone(seeded, api_client):
    """旧 POST /users/register 已废弃 → 410"""
    r = await api_client.post(
        "/api/v1/users/register", json={"user_type": "individual"}
    )
    assert r.status_code == 410


async def test_write_endpoints_require_auth(seeded, api_client):
    """写接口未登录 → 401（HTTPBearer auto_error=False 统一返 401，不返 422）"""
    cases = [
        ("post", "/api/v1/enterprises", {"name": "x"}),
        ("post", "/api/v1/individuals", {}),
        ("put", f"/api/v1/enterprises/{seeded.enterprise_id}", {}),
        ("put", f"/api/v1/individuals/{seeded.individual_id}", {}),
        ("post", "/api/v1/crawler/run", None),
        ("post", "/api/v1/parser/run", None),
    ]
    for method, path, body in cases:
        call = getattr(api_client, method)
        r = await call(path, json=body) if body is not None else await call(path)
        assert r.status_code == 401, (
            f"{method.upper()} {path} 未登录应 401，实际 {r.status_code}"
        )


async def test_put_enterprise_forbidden_other_owner(seeded, api_client):
    """归属校验：登录用户改别人的企业画像 → 403"""
    token = (
        await api_client.post(
            "/api/v1/auth/register", json={"account": "13800138010", "password": PWD}
        )
    ).json()["access_token"]
    r = await api_client.put(
        f"/api/v1/enterprises/{seeded.enterprise_id}",
        json={"revenue_estimate": "5000万-1亿"},
        headers=_auth(token),
    )
    assert r.status_code == 403


# ============================================================
# 匿名对话 + 登录后导入（决策 5）
# ============================================================
async def test_anonymous_chat_runs_without_user(seeded, api_client):
    """匿名对话（不传 user_id）：能跑通、不崩、user_id 返 None"""
    r = await api_client.post(
        "/api/v1/chat",
        json={"user_type": "individual", "message": "福州市有什么就业补贴？"},
    )
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["user_id"] is None  # 匿名
    assert b["answer"]  # 有回复（policy_qa/general 不依赖画像）


async def test_import_anonymous(seeded, api_client):
    """登录后导入匿名匹配结果 + 对话消息，归档到当前用户"""
    reg = await api_client.post(
        "/api/v1/auth/register", json={"account": "13800138020", "password": PWD}
    )
    token = reg.json()["access_token"]
    uid = reg.json()["user"]["id"]

    r = await api_client.post(
        "/api/v1/auth/import-anonymous",
        headers=_auth(token),
        json={
            "match": {
                "user_type": "individual",
                "items": [
                    {
                        "policy_id": seeded.policy_ids[0],
                        "match_score": 90,
                        "match_level": "high",
                    },
                    {
                        "policy_id": seeded.policy_ids[1],
                        "match_score": 75,
                        "match_level": "medium",
                    },
                ],
            },
            "messages": [
                {"role": "user", "content": "你好"},
                {"role": "assistant", "content": "您好，有什么可以帮您？"},
            ],
        },
    )
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["imported_match_results"] == 2
    assert b["imported_messages"] == 2

    # 匹配结果已落 match_results（属当前用户）
    from sqlalchemy import select

    from app.models.match_result import MatchResult

    async with seeded.sessionmaker() as s:
        rows = (
            await s.execute(select(MatchResult).where(MatchResult.user_id == uid))
        ).scalars().all()
    assert len(rows) == 2

    # 对话消息已写入该用户历史（session_id=user_id）
    h = await api_client.get(f"/api/v1/chat/{uid}/history")
    assert h.status_code == 200
    assert len(h.json()["messages"]) == 2


async def test_import_anonymous_requires_auth(seeded, api_client):
    """import-anonymous 未登录 → 401"""
    r = await api_client.post(
        "/api/v1/auth/import-anonymous", json={"messages": []}
    )
    assert r.status_code == 401


# ============================================================
# 企业创建（工商同步失败回归：create_enterprise 漏写 await 曾致 500）
# ============================================================
async def test_create_enterprise_sync_failure_returns_200(
    seeded, api_client, monkeypatch
):
    """工商同步失败（sync_info 无 completeness）→ 端点走 else 分支取完整度，
    应返回 200 + 整数 profile_completeness。

    回归 enterprises.py 中 `_get_completeness(...)` 漏写 await 的 bug：
    该协程被直接塞入响应模型，Pydantic 校验失败抛 500。
    触发条件为「sync_info 不含 completeness key」——而企业的 sync_info
    从不含该 key，故每次创建企业都走 else 分支，并非仅工商失败时才崩。
    """
    import app.api.v1.enterprises as ent_mod
    from app.core.exceptions import EnterpriseNotFoundError

    token = (
        await api_client.post(
            "/api/v1/auth/register",
            json={
                "account": "13800138030",
                "password": PWD,
                "user_type": "enterprise",
            },
        )
    ).json()["access_token"]

    # mock 工商查询：让 sync_service.sync 抛 EnterpriseNotFoundError（模拟工商网查不到），
    # 从而 sync_info 走「未找到」分支、不含 completeness key，精确复现 bug 路径。
    class _FailingDataService:
        async def lookup_by_name(self, name):
            raise EnterpriseNotFoundError(name)

        async def lookup_by_credit_code(self, credit_code):
            raise EnterpriseNotFoundError(credit_code)

    monkeypatch.setattr(
        ent_mod, "get_enterprise_data_service", lambda: _FailingDataService()
    )

    r = await api_client.post(
        "/api/v1/enterprises",
        json={"name": "工商网查无此公司"},
        headers=_auth(token),
    )
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["enterprise_id"]  # 企业已创建
    # 关键断言：完整度必须是 int，而非漏 await 时塞入的协程对象
    assert isinstance(b["profile_completeness"], int)
    assert any("未找到" in s for s in b["suggestions"])  # 工商同步确实失败了
