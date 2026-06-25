"""定时任务：画像完善提醒

查询 profile_completeness < 100 且超过 24 小时未提醒的用户，
在 notifications 表插入一条提醒记录。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

# 提醒间隔：24 小时
REMIND_INTERVAL_HOURS = 24


async def send_profile_reminders() -> dict:
    """发送画像完善提醒"""
    from sqlalchemy import select

    from app.core.database import async_session_factory
    from app.models.notification import Notification
    from app.models.user import User
    from app.utils.id_gen import gen_notification_id

    reminded = 0
    errors = []

    async with async_session_factory() as db:
        # 查询需要提醒的用户
        threshold = datetime.utcnow() - timedelta(hours=REMIND_INTERVAL_HOURS)
        stmt = (
            select(User)
            .where(
                User.profile_completeness < 100,
                (User.profile_remind_at.is_(None)) | (User.profile_remind_at < threshold),
            )
        )
        result = await db.execute(stmt)
        users = result.scalars().all()

        if not users:
            logger.info("无需提醒的用户")
            return {"task": "profile_remind", "reminded": 0}

        logger.info("发现 %d 个用户需要画像提醒", len(users))
        for user in users:
            try:
                # 计算缺失维度，生成提醒内容
                total_score = user.profile_completeness
                prompt = f"您的画像完整度为 {total_score}/100，建议补充缺失信息以提高政策匹配精准度。"

                notification = Notification(
                    notification_id=gen_notification_id(),
                    user_id=user.id,
                    type="profile_remind",
                    title="画像完善提醒",
                    content=prompt,
                    priority="low",
                    status="pending",
                    channel="in_app",
                    sent_at=datetime.utcnow(),
                )
                db.add(notification)
                await db.commit()

                # 更新用户的提醒时间
                user.profile_remind_at = datetime.utcnow()
                await db.commit()

                reminded += 1
            except Exception as e:
                errors.append(f"{user.id}: {e}")
                logger.error("画像提醒失败 %s: %s", user.id, e)

    logger.info("画像提醒完成: %d/%d", reminded, len(users))
    return {"task": "profile_remind", "reminded": reminded, "errors": errors}
