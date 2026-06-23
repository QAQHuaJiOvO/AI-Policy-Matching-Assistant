"""APScheduler 定时任务

定时任务：
- 每日凌晨 2 点：政策采集（daily_crawl）
- 每日凌晨 3 点：待解析政策拆解（parse_pending）
- 每日凌晨 4 点：全量匹配（daily_match）
- 每小时：画像完善提醒（profile_remind）

通过 SCHEDULER_ENABLED 环境变量控制是否启用。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# 延迟导入，避免循环引用
_scheduler = None


def init_scheduler() -> None:
    """初始化并启动 APScheduler 定时任务"""
    if not _should_enable():
        logger.info("调度器未启用 (SCHEDULER_ENABLED=false)")
        return

    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    global _scheduler
    _scheduler = AsyncIOScheduler()

    from app.scheduler.daily_crawl import daily_crawl
    from app.scheduler.parse import parse_pending_policies
    from app.scheduler.match import daily_full_match
    from app.scheduler.profile_remind import send_profile_reminders

    _scheduler.add_job(
        daily_crawl, "cron", hour=2, minute=0,
        id="daily_crawl", replace_existing=True,
    )
    _scheduler.add_job(
        parse_pending_policies, "cron", hour=3, minute=0,
        id="parse_pending", replace_existing=True,
    )
    _scheduler.add_job(
        daily_full_match, "cron", hour=4, minute=0,
        id="daily_match", replace_existing=True,
    )
    _scheduler.add_job(
        send_profile_reminders, "cron", minute=0,
        id="profile_remind", replace_existing=True,
    )

    _scheduler.start()
    logger.info("调度器已启动 (4 个定时任务)")


def get_scheduler():
    """获取调度器实例（用于手动触发测试）"""
    return _scheduler


def shutdown_scheduler() -> None:
    """关闭调度器"""
    if _scheduler:
        _scheduler.shutdown(wait=False)
        logger.info("调度器已关闭")


def _should_enable() -> bool:
    """判断是否应启用调度器"""
    from app.config import settings
    return bool(getattr(settings, "SCHEDULER_ENABLED", False))
