"""对话 API 测试（POST /chat + GET/DELETE history）"""

from __future__ import annotations

import httpx
import pytest
from httpx import ASGITransport

from app.api.deps import get_db


@pytest.fixture
def app_with_overridden_db(seeded):
    """覆盖 get_db 依赖，指向测试引擎"""
    from app.main import app

    async def _override():
        async with seeded.sessionmaker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = _override
    yield app
    app.dependency_overrides.clear()


async def test_chat_unknown_user_404(app_with_overridden_db):
    app = app_with_overridden_db
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        r = await client.post(
            "/api/v1/chat",
            json={"user_id": "nonexistent", "message": "你好"},
        )
    assert r.status_code == 404


async def test_chat_anonymous_allowed(app_with_overridden_db):
    """user_id 留空 = 匿名对话，合法（不再 422），能返回回复"""
    app = app_with_overridden_db
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        r = await client.post(
            "/api/v1/chat",
            json={"user_id": None, "message": "你好"},
        )
    assert r.status_code == 200, r.text
    assert r.json()["user_id"] is None  # 匿名


async def test_chat_match_and_history(app_with_overridden_db, seeded):
    app = app_with_overridden_db
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 1. 匹配对话
        r = await client.post(
            "/api/v1/chat",
            json={
                "user_id": seeded.individual_user_id,
                "message": "我能申请什么政策？",
            },
        )
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["intent"] == "profile_match"
        assert data["answer"]
        assert data["user_type"] == "individual"
        assert data["used_llm_backend"] == "mock"
        assert isinstance(data["followup_questions"], list)
        session_id = data["session_id"]
        assert session_id

        # 2. 读取历史（应有 user + assistant 至少 2 条）
        r2 = await client.get(f"/api/v1/chat/{session_id}/history")
        assert r2.status_code == 200
        msgs = r2.json()["messages"]
        assert len(msgs) >= 2
        roles = [m["role"] for m in msgs]
        assert "user" in roles and "assistant" in roles

        # 3. 多轮：带 session_id 再问一句
        r3 = await client.post(
            "/api/v1/chat",
            json={
                "user_id": seeded.individual_user_id,
                "message": "谢谢",
                "session_id": session_id,
            },
        )
        assert r3.status_code == 200
        r4 = await client.get(f"/api/v1/chat/{session_id}/history")
        msgs2 = r4.json()["messages"]
        assert len(msgs2) >= 4  # 2 轮 = 4 条

        # 4. 清空历史
        r5 = await client.delete(f"/api/v1/chat/{session_id}/history")
        assert r5.status_code == 200
        assert r5.json()["cleared"] is True
        r6 = await client.get(f"/api/v1/chat/{session_id}/history")
        assert r6.json()["messages"] == []


async def test_chat_history_empty_for_unknown_session(app_with_overridden_db):
    app = app_with_overridden_db
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        r = await client.get("/api/v1/chat/never-existed/history")
    assert r.status_code == 200
    assert r.json()["messages"] == []


async def test_chat_policy_qa(app_with_overridden_db, seeded):
    app = app_with_overridden_db
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        r = await client.post(
            "/api/v1/chat",
            json={
                "user_id": seeded.individual_user_id,
                "message": "高新技术企业有什么补贴？",
            },
        )
    assert r.status_code == 200
    data = r.json()
    assert data["intent"] == "policy_qa"
    assert data["answer"]
