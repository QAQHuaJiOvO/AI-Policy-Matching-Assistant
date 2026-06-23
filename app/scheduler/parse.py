"""每日定时任务：待解析政策拆解

查询 parse_status='pending_parse' 的政策，调用 ParserPipeline 逐条拆解。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


async def parse_pending_policies() -> dict:
    """拆解所有待解析政策"""
    from app.core.database import async_session_factory
    from app.models.policy import Policy
    from app.services.parser.pipeline import ParserPipeline

    total = 0
    success = 0
    errors = []

    async with async_session_factory() as db:
        pipeline = ParserPipeline(db=db)

        # 查询所有待解析政策
        stmt = (
            Policy.__table__.select()
            .where(Policy.parse_status == "pending_parse")
        )
        result = await db.execute(stmt)
        policies = result.scalars().all()

        if not policies:
            logger.info("无待解析政策")
            return {"task": "parse_pending", "total": 0, "success": 0, "errors": []}

        logger.info("发现 %d 条待解析政策，开始拆解...", len(policies))
        for pol in policies:
            try:
                ok = await pipeline.run(pol)
                if ok:
                    success += 1
            except Exception as e:
                errors.append(f"{pol.policy_id}: {e}")
                logger.error("政策拆解失败 %s: %s", pol.policy_id, e)
            total += 1

    logger.info("政策拆解完成: %d/%d 成功", success, total)
    return {"task": "parse_pending", "total": total, "success": success, "errors": errors}
