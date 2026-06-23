"""爬虫后端工厂单例

按 settings.CRAWLER_BACKEND 选 httpx/mock，初始化失败时降级 Mock
（与 get_llm_client / get_embedding_client 模式一致）。
"""

from __future__ import annotations

import logging
from typing import Optional

from app.config import settings
from app.services.crawler.base import PolicyCrawlerBackend
from app.services.crawler.mock_crawler import MockCrawler

logger = logging.getLogger(__name__)

_crawler_backend_instance: Optional[PolicyCrawlerBackend] = None


def get_crawler_backend() -> PolicyCrawlerBackend:
    """获取爬虫后端单例"""
    global _crawler_backend_instance
    if _crawler_backend_instance is not None:
        return _crawler_backend_instance

    backend = settings.CRAWLER_BACKEND.lower()
    if backend == "mock":
        logger.info("Crawler 使用 MockCrawler")
        _crawler_backend_instance = MockCrawler()
        return _crawler_backend_instance

    # 默认 httpx
    try:
        from app.services.crawler.http_crawler import HttpxBSCrawler

        _crawler_backend_instance = HttpxBSCrawler()
        logger.info("Crawler 使用 HttpxBSCrawler (UA=%s)", settings.CRAWLER_USER_AGENT[:40])
    except Exception as e:
        logger.warning("HttpxCrawler 初始化失败，降级 Mock: %s", e)
        _crawler_backend_instance = MockCrawler()

    return _crawler_backend_instance


def reset_crawler_backend() -> None:
    """重置单例（测试用）"""
    global _crawler_backend_instance
    _crawler_backend_instance = None
