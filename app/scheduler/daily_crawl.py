"""每日定时任务：政策采集

调用现有 CrawlerService 执行多源政策采集。由 APScheduler 每日凌晨 2 点调度，
返回 dict 供调度器记录结果。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


async def daily_crawl() -> dict:
    """执行每日政策采集

    通过 CrawlerService.run_all 跑全量源（单源上限 5 条/天）。run_all 内部对单源/
    单条异常已做 try/except 吞掉，但只 flush 不提交——事务提交是本函数职责
    （对齐 scripts/run_crawler.py）。commit 放 try 外：run_all 成功才提交，
    抛错绝不提交（async with 退出时安全回滚，无半提交状态）。

    Returns:
        {"task","count","errors","sources"} —— count 为新增条数；errors 在 run_all
        自身抛环境级异常（如 yaml 读失败）或 commit 失败时非空；sources 为各源摘要。
    """
    from app.core.database import async_session_factory
    from app.services.crawler.crawler_service import CrawlerService

    count = 0
    errors: list[str] = []
    sources_summary: list[dict] = []
    results = None

    async with async_session_factory() as db:
        service = CrawlerService(db=db)
        try:
            results = await service.run_all(max_per_source=5)
        except Exception as e:
            # run_all 已吞单源/单条异常；到这里通常是环境级错误（yaml 加载失败等）
            errors.append(str(e))
            logger.exception("每日采集异常: %s", e)

        if results is not None:
            count = sum(r.new_written for r in results)
            sources_summary = [
                {
                    "source": r.source_name,
                    "new": r.new_written,
                    "duplicate": r.skipped_duplicate,
                    "invalid": r.skipped_invalid,
                    "failed": r.failed,
                }
                for r in results
            ]
            try:
                await db.commit()
            except Exception as e:
                # commit 自身失败（极少见）也要兜住，不让调度任务向外冒泡
                errors.append(f"commit 失败: {e}")
                logger.exception("每日采集提交失败: %s", e)
            else:
                logger.info("每日采集完成: 新增 %d 条原始政策", count)
                for s in sources_summary:
                    logger.info(
                        "  源 %s: new=%d dup=%d inv=%d fail=%d",
                        s["source"],
                        s["new"],
                        s["duplicate"],
                        s["invalid"],
                        s["failed"],
                    )

    return {
        "task": "daily_crawl",
        "count": count,
        "errors": errors,
        "sources": sources_summary,
    }
