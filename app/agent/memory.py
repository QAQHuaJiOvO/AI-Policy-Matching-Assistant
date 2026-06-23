"""对话记忆管理（设计 8.9）

设计 8.9 给的是 BaseChatMessageHistory 子类 + 同步 redis 调用。
本项目的 redis_client 是异步（redis.asyncio），同步子类会产生 sync/async 阻抗，
故改为自定义异步 ChatHistoryStore（功能等价：存储/读取/清空 + TTL + 内存兜底）。

降级：Redis 不可用时退化为进程内 dict（测试/离线环境可用）。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from app.core.redis_client import (
    cache_delete,
    get_redis,
    is_redis_available,
)

logger = logging.getLogger(__name__)

HISTORY_TTL_SECONDS = 86400 * 7  # 7 天
_HISTORY_KEY_PREFIX = "chat_history:"


class ChatHistoryStore:
    """对话历史存储抽象（异步）"""

    async def add_message(
        self, session_id: str, role: str, content: str
    ) -> None:
        ...

    async def get_messages(self, session_id: str) -> list[dict[str, Any]]:
        ...

    async def clear(self, session_id: str) -> bool:
        ...


class RedisChatHistoryStore(ChatHistoryStore):
    """Redis 实现：list 结构 + TTL"""

    def _key(self, session_id: str) -> str:
        return f"{_HISTORY_KEY_PREFIX}{session_id}"

    async def add_message(
        self, session_id: str, role: str, content: str
    ) -> None:
        redis = await get_redis()
        if redis is None:
            return
        entry = json.dumps(
            {"role": role, "content": content}, ensure_ascii=False
        )
        key = self._key(session_id)
        await redis.rpush(key, entry)
        await redis.expire(key, HISTORY_TTL_SECONDS)

    async def get_messages(self, session_id: str) -> list[dict[str, Any]]:
        redis = await get_redis()
        if redis is None:
            return []
        key = self._key(session_id)
        raw_list = await redis.lrange(key, 0, -1)
        out: list[dict[str, Any]] = []
        for raw in raw_list:
            try:
                out.append(json.loads(raw))
            except (json.JSONDecodeError, TypeError):
                continue
        return out

    async def clear(self, session_id: str) -> bool:
        return await cache_delete(self._key(session_id))


class InMemoryChatHistoryStore(ChatHistoryStore):
    """进程内 dict 实现（Redis 不可用 / 测试用）"""

    def __init__(self) -> None:
        self._data: dict[str, list[dict[str, Any]]] = {}

    async def add_message(
        self, session_id: str, role: str, content: str
    ) -> None:
        self._data.setdefault(session_id, []).append(
            {"role": role, "content": content}
        )

    async def get_messages(self, session_id: str) -> list[dict[str, Any]]:
        return list(self._data.get(session_id, []))

    async def clear(self, session_id: str) -> bool:
        existed = session_id in self._data
        self._data.pop(session_id, None)
        return existed


# ---- 工厂 ----
_history_store_instance: Optional[ChatHistoryStore] = None


def get_chat_history_store() -> ChatHistoryStore:
    """获取对话历史存储单例

    Redis 可用 -> RedisChatHistoryStore；否则 InMemoryChatHistoryStore。
    注意：is_redis_available() 须先调用过 get_redis()（应用 lifespan 会触发）。
    测试中 CACHE_BACKEND != redis 时直接走内存。
    """
    global _history_store_instance
    if _history_store_instance is not None:
        return _history_store_instance

    if is_redis_available():
        logger.info("对话历史使用 RedisChatHistoryStore")
        _history_store_instance = RedisChatHistoryStore()
    else:
        logger.info("对话历史使用 InMemoryChatHistoryStore（Redis 不可用）")
        _history_store_instance = InMemoryChatHistoryStore()
    return _history_store_instance


def reset_chat_history_store() -> None:
    """重置单例（测试用）"""
    global _history_store_instance
    _history_store_instance = None
