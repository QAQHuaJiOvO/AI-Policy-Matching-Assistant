"""每日定时任务：全量匹配

遍历所有有画像的用户（企业 + 个人），对每个用户调用 ``recalc_user`` 重新匹配
并把结果落库（删旧插新），供「预计算离线匹配」查询（``GET /match/user/{user_id}``）
秒回。``recalc_user`` 同时被画像变更的增量刷新（``trigger_recalc``）复用，
保证单用户重算逻辑只有一处实现。

每用户独立事务：单用户失败不影响其他用户已落库的结果。
"""

from __future__ import annotations

import logging

from sqlalchemy import select

logger = logging.getLogger(__name__)


async def daily_full_match() -> dict:
    """执行每日全量匹配：遍历活跃用户，重算并落库（删旧插新）。

    串行执行（种子规模仅个位数用户，约数分钟）。用户量增大时应改为并发
    （复用精细匹配同款 ``asyncio.gather`` + ``Semaphore``），本实现不为当前
    规模过度设计。单用户重算逻辑复用 ``recalc_user``（画像变更增量刷新也用它）。

    Returns:
        ``{task, total, success, matched, errors}``——``total`` 为活跃用户总数，
        ``success`` 为成功落库的用户数，``matched`` 为落库的匹配结果总条数。
    """
    from app.core.database import async_session_factory
    from app.models.user import User
    from app.services.matcher.match_pipeline import recalc_user

    # 第一段会话：仅查询活跃用户列表
    async with async_session_factory() as db:
        users = (
            await db.execute(
                select(User).where(User.profile_completeness > 0)
            )
        ).scalars().all()

    if not users:
        logger.info("无活跃用户需要匹配")
        return {
            "task": "daily_match",
            "total": 0,
            "success": 0,
            "matched": 0,
            "errors": [],
        }

    logger.info("开始全量匹配: %d 个活跃用户", len(users))

    success = 0
    matched = 0
    errors: list[str] = []

    for user in users:
        # 单用户独立 session + 独立事务（失败隔离），逻辑见 recalc_user
        r = await recalc_user(user.id)
        if r["error"]:
            errors.append(f"{user.id}: {r['error']}")
        else:
            success += 1
            matched += r["matched"]

    logger.info(
        "全量匹配完成: 成功 %d / %d 用户, 共 %d 条匹配, %d 个错误",
        success,
        len(users),
        matched,
        len(errors),
    )
    return {
        "task": "daily_match",
        "total": len(users),
        "success": success,
        "matched": matched,
        "errors": errors,
    }
