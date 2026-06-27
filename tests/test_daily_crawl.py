"""daily_crawl 定时任务编排测试（纯 mock）

锁住历史 bug：原代码调用不存在的 service.crawl_all(max_pages=5) 且漏 commit，
导致每日采集哑火（await 一个 MagicMock 自动属性抛 TypeError 被 except 吞，0 新增）。

本测试用纯 mock 验证编排职责（不碰真实 DB / 网络）：
  1. 调用的是 run_all(max_per_source=5)（不是 crawl_all）。
  2. run_all 返回 list 后正确汇总 new_written 为 count。
  3. 正常路径 commit 被调用（数据落库）。
  4. run_all 抛环境级异常时 count=0、errors 非空、commit 不被调用（事务安全回滚）。
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock


class _FakeSession:
    """AsyncSession 替身：仅跟踪 commit（service 已被 mock，flush/add 不会被调）"""

    def __init__(self):
        self.committed = False

    async def commit(self):
        self.committed = True

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _wire(monkeypatch, *, return_value=None, side_effect=None):
    """统一接线：patch async_session_factory + CrawlerService，返回 (session, service_mock)。

    daily_crawl 函数体内 `from app.core.database import async_session_factory`
    与 `from ... import CrawlerService`（每次调用重新解析模块属性），
    故 patch 打在源模块即可生效。
    """
    session = _FakeSession()
    monkeypatch.setattr("app.core.database.async_session_factory", lambda: session)
    service_mock = MagicMock()
    service_mock.run_all = AsyncMock(return_value=return_value, side_effect=side_effect)
    monkeypatch.setattr(
        "app.services.crawler.crawler_service.CrawlerService",
        lambda **kw: service_mock,
    )
    return session, service_mock


def _fake_result(source_name: str, new_written: int) -> MagicMock:
    """构造 CrawlRunResult 替身（只用到计数与 source_name）"""
    r = MagicMock()
    r.source_name = source_name
    r.new_written = new_written
    r.skipped_duplicate = 0
    r.skipped_invalid = 0
    r.failed = 0
    return r


async def test_normal_path_calls_run_all_and_commits(monkeypatch):
    """正常路径：调用 run_all(max_per_source=5)，count 汇总正确，commit 被调用"""
    session, svc = _wire(
        monkeypatch,
        return_value=[
            _fake_result("福建省科技厅", 3),
            _fake_result("福州市人社局", 2),
        ],
    )

    from app.scheduler.daily_crawl import daily_crawl

    result = await daily_crawl()

    svc.run_all.assert_awaited_once_with(max_per_source=5)  # 锁方法名 bug
    assert result["task"] == "daily_crawl"
    assert result["count"] == 5
    assert result["errors"] == []
    assert session.committed is True  # 锁漏 commit bug
    assert len(result["sources"]) == 2
    assert result["sources"][0]["new"] == 3
    assert result["sources"][1]["new"] == 2


async def test_run_all_exception_no_commit(monkeypatch):
    """run_all 抛环境级异常：count=0、errors 非空、commit 不被调用（安全回滚）"""
    session, svc = _wire(monkeypatch, side_effect=RuntimeError("yaml 加载失败"))

    from app.scheduler.daily_crawl import daily_crawl

    result = await daily_crawl()

    svc.run_all.assert_awaited_once_with(max_per_source=5)
    assert result["task"] == "daily_crawl"
    assert result["count"] == 0
    assert len(result["errors"]) == 1
    assert "yaml 加载失败" in result["errors"][0]
    assert session.committed is False  # 异常路径绝不提交
    assert result["sources"] == []


async def test_empty_results_still_commits(monkeypatch):
    """边界：run_all 返回空列表——count=0 但仍走 commit（无 pending 数据，空提交安全）"""
    session, svc = _wire(monkeypatch, return_value=[])

    from app.scheduler.daily_crawl import daily_crawl

    result = await daily_crawl()

    svc.run_all.assert_awaited_once_with(max_per_source=5)
    assert result["count"] == 0
    assert result["errors"] == []
    assert session.committed is True
    assert result["sources"] == []
