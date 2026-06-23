"""Redis 客户端（异步单例）

用途：
- 对话历史（设计 §8.9，TTL 7 天）
- 通用 JSON 缓存（profile 完整度 / match 结果等）

降级策略：连不上不阻塞启动，仅日志警告；上层调用请先 `is_available()` 判断。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from app.config import settings

logger = logging.getLogger(__name__)

_redis_instance: Optional[Any] = None  # redis.asyncio.Redis
_redis_available: bool = False


async def get_redis() -> Any:
    """获取 Redis 异步单例

    首次调用时建立连接，ping 失败则标记不可用但不抛异常。
    后续调用直接返回缓存的客户端（即使不可用也返回，方便统一接口）。
    """
    global _redis_instance, _redis_available

    if _redis_instance is not None:
        return _redis_instance

    if not settings.use_redis_cache:
        # 显式声明不用 Redis
        logger.info("CACHE_BACKEND != redis，跳过 Redis 初始化")
        _redis_available = False
        return None

    try:
        import redis.asyncio as aioredis

        _redis_instance = aioredis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            encoding="utf-8",
        )
        await _redis_instance.ping()
        _redis_available = True
        logger.info("Redis 已连接: %s", settings.REDIS_URL)
    except ImportError:
        logger.warning("未安装 redis 包，对话历史/缓存不可用")
        _redis_available = False
        _redis_instance = None
    except Exception as e:
        logger.warning(
            "Redis 连接失败（%s）—— 对话历史/缓存将不可用，应用仍可启动",
            e,
        )
        _redis_available = False
        _redis_instance = None

    return _redis_instance


def is_redis_available() -> bool:
    """Redis 是否当前可用（须先调用过 get_redis）"""
    return _redis_available


def reset_redis() -> None:
    """重置单例（测试用）"""
    global _redis_instance, _redis_available
    if _redis_instance is not None:
        try:
            import asyncio

            asyncio.get_event_loop().create_task(_redis_instance.aclose())
        except Exception:
            pass
    _redis_instance = None
    _redis_available = False


# ---- 通用 JSON 缓存辅助 ----

async def cache_json_get(key: str, ttl_aware: bool = False) -> Optional[Any]:
    """读取 JSON 缓存

    Args:
        key: Redis key
        ttl_aware: 是否返回 (value, ttl) 元组

    Returns:
        反序列化后的对象；Redis 不可用时返回 None。
    """
    if not _redis_available or _redis_instance is None:
        return None
    try:
        raw = await _redis_instance.get(key)
        if raw is None:
            return None
        value = json.loads(raw)
        if ttl_aware:
            ttl = await _redis_instance.ttl(key)
            return value, ttl
        return value
    except Exception as e:
        logger.warning("cache_json_get(%s) 失败: %s", key, e)
        return None


async def cache_json_set(
    key: str, value: Any, ttl_seconds: Optional[int] = None
) -> bool:
    """写入 JSON 缓存"""
    if not _redis_available or _redis_instance is None:
        return False
    try:
        raw = json.dumps(value, ensure_ascii=False, default=str)
        if ttl_seconds is not None:
            await _redis_instance.set(key, raw, ex=ttl_seconds)
        else:
            await _redis_instance.set(key, raw)
        return True
    except Exception as e:
        logger.warning("cache_json_set(%s) 失败: %s", key, e)
        return False


async def cache_delete(key: str) -> bool:
    """删除缓存 key"""
    if not _redis_available or _redis_instance is None:
        return False
    try:
        await _redis_instance.delete(key)
        return True
    except Exception as e:
        logger.warning("cache_delete(%s) 失败: %s", key, e)
        return False
