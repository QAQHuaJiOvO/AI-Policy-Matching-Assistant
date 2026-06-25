"""每日定时任务：全量匹配

遍历所有有画像的用户（企业 + 个人），调用 MatchPipeline 重新匹配并把结果
落库（删旧插新），供「预计算离线匹配」查询（GET /match/user/{user_id}）秒回。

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
    规模过度设计。

    Returns:
        ``{task, total, success, matched, errors}``——``total`` 为活跃用户总数，
        ``success`` 为成功落库的用户数，``matched`` 为落库的匹配结果总条数。
    """
    from app.core.database import async_session_factory
    from app.models.enterprise import Enterprise
    from app.models.individual import Individual
    from app.models.user import User
    from app.services.matcher.match_pipeline import MatchPipeline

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
        user_id = user.id
        # 每用户独立会话 + 独立事务（失败隔离：某用户异常不影响其他用户）
        try:
            async with async_session_factory() as db:
                pipeline = MatchPipeline(db=db)
                # match_by_user_id 内部加载完整画像并调 match_realtime
                result = await pipeline.match_by_user_id(user_id=user_id)

                # 取 entity_id（enterprise_id / individual_id），仅记录用
                entity_id: str | None = None
                if user.user_type == "enterprise":
                    ent = (
                        await db.execute(
                            select(Enterprise).where(Enterprise.user_id == user_id)
                        )
                    ).scalar_one_or_none()
                    entity_id = ent.enterprise_id if ent else None
                elif user.user_type == "individual":
                    ind = (
                        await db.execute(
                            select(Individual).where(Individual.user_id == user_id)
                        )
                    ).scalar_one_or_none()
                    entity_id = ind.individual_id if ind else None

                written = await pipeline.persist_results(
                    db=db,
                    user_id=user_id,
                    user_type=user.user_type,
                    entity_id=entity_id,
                    items=result.get("items", []),
                )
                await db.commit()  # 成功才提交

            success += 1
            matched += written
            logger.info("用户 %s 匹配完成: %d 条已落库", user_id, written)
        except Exception as e:
            # async with 退出时已自动 rollback，该用户保留上一批结果
            errors.append(f"{user_id}: {type(e).__name__}: {e}")
            logger.exception("用户匹配失败 %s", user_id)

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
