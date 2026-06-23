"""前端静态资源挂载测试（Track D）

覆盖：
- GET / 返回前端 HTML（含标题、引用静态资源）
- /static/{index.html, app.js, styles.css} 可访问
- GET /info 返回后端运行信息（原根路径 JSON 迁移目标）
- GET /docs 未被破坏（回归）
"""

from __future__ import annotations

import httpx
import pytest_asyncio
from httpx import ASGITransport


@pytest_asyncio.fixture
async def web_client():
    """前端测试客户端（无需 DB / lifespan，仅静态与根级路由）"""
    from app.main import app

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


async def test_root_serves_html(web_client):
    """GET / 应渲染前端单页"""
    r = await web_client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "福建省政策匹配助手" in r.text
    # 应引用前端静态资源
    assert "/static/app.js" in r.text
    assert "/static/styles.css" in r.text


async def test_static_index_html(web_client):
    r = await web_client.get("/static/index.html")
    assert r.status_code == 200
    assert "政策匹配助手" in r.text


async def test_static_app_js(web_client):
    r = await web_client.get("/static/app.js")
    assert r.status_code == 200
    assert "window.app" in r.text
    # 实时匹配请求体关键字段
    assert "/match/realtime" in r.text


async def test_static_styles_css(web_client):
    r = await web_client.get("/static/styles.css")
    assert r.status_code == 200
    assert "x-cloak" in r.text


async def test_info_returns_backends(web_client):
    """GET /info 应返回含 backends 的运行信息"""
    r = await web_client.get("/info")
    assert r.status_code == 200
    data = r.json()
    assert data["name"] == "AI+政策助手"
    assert "backends" in data
    backends = data["backends"]
    for key in ("llm", "embedding", "vector_store", "crawler"):
        assert key in backends


async def test_docs_still_served(web_client):
    """回归：/docs 仍可访问"""
    r = await web_client.get("/docs")
    assert r.status_code == 200
