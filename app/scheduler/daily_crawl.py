"""每日定时任务：政策采集

调用现有 CrawlerService 执行多源政策采集。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


async def daily_crawl() -> dict:
    """执行每日政策采集"""
    from app.core.database import async_session_factory
    from app.services.crawler.crawler_service import CrawlerService

    count = 0
    errors = []

    async with async_session_factory() as db:
        service = CrawlerService(db=db)
        try:
            result = await service.crawl_all(max_pages=5)
            count = result.get("craw_count", 0)
            logger.info("每日采集完成: 新增 %d 条原始政策", count)
        except Exception as e:
            errors.append(str(e))
            logger.error("每日采集失败: %s", e)

    return {"task": "daily_crawl", "count": count, "errors": errors}
