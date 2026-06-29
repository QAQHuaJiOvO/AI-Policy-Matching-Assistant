"""对话流式 API 测试（POST /chat/stream，SSE 分阶段 + 回复切片）"""

from __future__ import annotations

import json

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


async def _stream_events(client, payload):
    """POST /chat/stream，收集全部 SSE 事件（data: 行的 JSON）"""
    events = []
    async with client.stream("POST", "/api/v1/chat/stream", json=payload) as resp:
        assert resp.status_code == 200
        async for line in resp.aiter_lines():
            line = line.strip()
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    return events


async def test_chat_stream_anonymous_events(app_with_overridden_db):
    """匿名对话：事件序列含 intent / answer_delta / done / close，answer 可累加"""
    app = app_with_overridden_db
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        events = await _stream_events(client, {"user_id": None, "message": "你好"})

    types = [e["type"] for e in events]
    assert "intent" in types
    assert types.count("answer_delta") >= 1
    assert "done" in types
    assert types[-1] == "close"

    done = next(e for e in events if e["type"] == "done")["result"]
    assert done["user_id"] is None  # 匿名
    assert done["answer"]
    # answer_delta 累加应等于 done.answer（切片可还原）
    acc = "".join(e["content"] for e in events if e["type"] == "answer_delta")
    assert acc == done["answer"]


async def test_chat_stream_login_result(app_with_overridden_db, seeded):
    """登录态：done.result 含 session_id / intent / answer，backend=mock"""
    app = app_with_overridden_db
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        events = await _stream_events(
            client,
            {"user_id": seeded.individual_user_id, "message": "我能申请什么政策？"},
        )
    done = next(e for e in events if e["type"] == "done")["result"]
    assert done["session_id"]
    assert done["intent"] == "profile_match"
    assert done["answer"]
    assert done["used_llm_backend"] == "mock"


async def test_chat_stream_writes_history(app_with_overridden_db, seeded):
    """登录态流式结束后落历史：GET history 有 user + assistant"""
    app = app_with_overridden_db
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        events = await _stream_events(
            client,
            {"user_id": seeded.individual_user_id, "message": "我能申请什么政策？"},
        )
        session_id = next(e for e in events if e["type"] == "done")["result"]["session_id"]
        r = await client.get(f"/api/v1/chat/{session_id}/history")
    assert r.status_code == 200
    msgs = r.json()["messages"]
    assert len(msgs) >= 2
    roles = [m["role"] for m in msgs]
    assert "user" in roles and "assistant" in roles


async def test_chat_stream_match_policies(app_with_overridden_db, seeded):
    """匹配意图：若召回有结果则出现 policies 事件；done.matched_policies 恒为 list"""
    app = app_with_overridden_db
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        events = await _stream_events(
            client,
            {"user_id": seeded.individual_user_id, "message": "我能申请什么政策？"},
        )
    types = [e["type"] for e in events]
    if "policies" in types:
        pol = next(e for e in events if e["type"] == "policies")
        assert isinstance(pol["items"], list)
    done = next(e for e in events if e["type"] == "done")["result"]
    assert isinstance(done["matched_policies"], list)


async def test_chat_stream_unknown_user_404(app_with_overridden_db):
    """不存在的 user_id：_prepare_chat 阶段 404，不进入流"""
    app = app_with_overridden_db
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        async with client.stream(
            "POST",
            "/api/v1/chat/stream",
            json={"user_id": "nonexistent", "message": "你好"},
        ) as resp:
            assert resp.status_code == 404
