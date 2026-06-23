"""对话记忆存储测试"""

from __future__ import annotations

from app.agent.memory import (
    InMemoryChatHistoryStore,
    get_chat_history_store,
    reset_chat_history_store,
)


async def test_inmemory_add_get_clear():
    store = InMemoryChatHistoryStore()
    await store.add_message("s1", "user", "你好")
    await store.add_message("s1", "assistant", "您好，有什么可以帮您？")
    msgs = await store.get_messages("s1")
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user"
    assert msgs[1]["role"] == "assistant"

    cleared = await store.clear("s1")
    assert cleared is True
    assert await store.get_messages("s1") == []

    # 再清一次：已不存在返回 False
    cleared2 = await store.clear("s1")
    assert cleared2 is False


async def test_sessions_isolated():
    store = InMemoryChatHistoryStore()
    await store.add_message("s1", "user", "A")
    await store.add_message("s2", "user", "B")
    assert len(await store.get_messages("s1")) == 1
    assert len(await store.get_messages("s2")) == 1
    assert (await store.get_messages("s2"))[0]["content"] == "B"


def test_factory_returns_inmemory_when_redis_off():
    """CACHE_BACKEND=memory（无 redis）时应拿到 InMemory 实现"""
    reset_chat_history_store()
    store = get_chat_history_store()
    assert isinstance(store, InMemoryChatHistoryStore)
    # 单例：再次获取同一实例
    assert get_chat_history_store() is store
