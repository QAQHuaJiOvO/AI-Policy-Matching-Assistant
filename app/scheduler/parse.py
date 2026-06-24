"""每日定时任务：待解析政策拆解

查询 parse_status='pending_parse' 的政策，调用 ParsePipeline 批量并发拆解
（并发限流/超时降级由 ParsePipeline 内部统一处理，同精细匹配）。
"""

from __future__ import annotations

import logging

from sqlalchemy import select

logger = logging.getLogger(__name__)


async def parse_pending_policies() -> dict:
    """拆解所有待解析政策（复用 ParsePipeline 批量并发）"""
    from app.core.database import async_session_factory
    from app.models.policy import Policy
    from app.services.parser.pipeline import ParsePipeline

    async with async_session_factory() as db:
        # 查询待解析政策（用于日志；run 内部会自行加载 pending）
        result = await db.execute(
            select(Policy).where(Policy.parse_status == "pending_parse")
        )
        pending = result.scalars().all()

        if not pending:
            logger.info("无待解析政策")
            return {"task": "parse_pending", "total": 0, "success": 0, "errors": []}

        logger.info("发现 %d 条待解析政策，开始批量拆解...", len(pending))

        pipeline = ParsePipeline(db=db)
        # 一次性批量并发拆解（pipeline 内部按 LLM_BATCH_CONCURRENCY 并发 LLM 调用）
        stats = await pipeline.run(limit=len(pending))
        await db.commit()

    # parsed + needs_review 都算成功完成拆解，failed 才是真失败
    success = stats["parsed"] + stats["needs_review"]
    logger.info(
        "政策拆解完成: %d/%d 成功（parsed=%d, needs_review=%d, failed=%d）",
        success,
        stats["total"],
        stats["parsed"],
        stats["needs_review"],
        stats["failed"],
    )
    return {
        "task": "parse_pending",
        "total": stats["total"],
        "success": success,
        "errors": [],
    }
