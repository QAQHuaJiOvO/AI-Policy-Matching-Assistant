"""政策采集模块

提供：
- CrawlerService：采集编排器
- get_crawler_backend()：单例工厂
- base / parser / dedup / source_loader 子模块
"""

from app.services.crawler.base import (
    PolicyCrawlerBackend,
    PolicyDetailRaw,
    PolicyListItem,
    PolicySource,
)
from app.services.crawler.crawler_service import (
    CrawlerService,
    CrawlResultItem,
    CrawlRunResult,
)
from app.services.crawler.factory import get_crawler_backend, reset_crawler_backend
from app.services.crawler.source_loader import load_sources

__all__ = [
    "PolicySource",
    "PolicyListItem",
    "PolicyDetailRaw",
    "PolicyCrawlerBackend",
    "CrawlerService",
    "CrawlResultItem",
    "CrawlRunResult",
    "get_crawler_backend",
    "reset_crawler_backend",
    "load_sources",
]
