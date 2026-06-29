"""MilvusVectorStore._connect 重试逻辑单元测试

不连真实 Milvus、不走 __init__（避免要求 pymilvus 连接），用 __new__ 绕过初始化
注入假 connections，验证：
- 全部重试都失败 → 抛 RuntimeError，且 connect 被调用 MILVUS_CONNECT_RETRIES 次
- 首次即成功 → 不抛、_connected=True、只调一次
- 前几次失败但后续恢复 → 在重试窗口内自愈（这正是加重试的核心场景）

背景：get_vector_store() 单例一次连接失败即永久降级空 InMemory，会让整个进程
向量召回恒为 0。_connect 加重试缓冲，覆盖 docker compose 启动竞态。
"""

from __future__ import annotations

import pytest

from app.core.vector_store import MilvusVectorStore


class _FakeConnections:
    """假 connections：计数 connect 调用；前 fail_times 次抛错，之后成功。"""

    def __init__(self, fail_times: int = 0) -> None:
        self.calls = 0
        self._fail_times = fail_times

    def connect(self, **kwargs):
        self.calls += 1
        if self.calls <= self._fail_times:
            raise RuntimeError("simulated milvus down")


def _make_store(fake: _FakeConnections) -> MilvusVectorStore:
    """绕过 __init__（不连真实 Milvus），注入假 connections。"""
    store = MilvusVectorStore.__new__(MilvusVectorStore)
    store._alias = "test_alias"
    store._connected = False
    store._connections = fake
    return store


def test_connect_retries_then_raises(monkeypatch):
    """全部重试失败 → RuntimeError，connect 被调 MILVUS_CONNECT_RETRIES 次"""
    monkeypatch.setattr("app.core.vector_store.settings.MILVUS_CONNECT_RETRIES", 3)
    monkeypatch.setattr(
        "app.core.vector_store.settings.MILVUS_CONNECT_RETRY_INTERVAL", 0.0
    )
    fake = _FakeConnections(fail_times=99)  # 永远失败
    store = _make_store(fake)

    with pytest.raises(RuntimeError, match="重试 3 次仍不可用"):
        store._connect()
    assert fake.calls == 3
    assert store._connected is False


def test_connect_succeeds_first_try(monkeypatch):
    """首次即成功 → 不抛、_connected=True、只调一次"""
    monkeypatch.setattr("app.core.vector_store.settings.MILVUS_CONNECT_RETRIES", 3)
    fake = _FakeConnections(fail_times=0)
    store = _make_store(fake)

    store._connect()
    assert fake.calls == 1
    assert store._connected is True


def test_connect_recovers_after_transient_failures(monkeypatch):
    """前 2 次失败、第 3 次成功 → 在重试窗口内自愈（核心场景）"""
    monkeypatch.setattr("app.core.vector_store.settings.MILVUS_CONNECT_RETRIES", 3)
    monkeypatch.setattr(
        "app.core.vector_store.settings.MILVUS_CONNECT_RETRY_INTERVAL", 0.0
    )
    fake = _FakeConnections(fail_times=2)
    store = _make_store(fake)

    store._connect()
    assert fake.calls == 3
    assert store._connected is True
