"""画像完善提醒定时任务测试

覆盖 app/scheduler/profile_remind.py 的 send_profile_reminders()：
- 正常路径：profile_completeness < 100 且未提醒/超过 24h 未提醒 → 提醒 + 写 notification + 刷新 profile_remind_at
- 无需提醒：完整度 100 / 24h 内已提醒 → 跳过

复用 conftest 的 seeded（含 in-memory sqlite + sessionmaker），通过 monkeypatch
把全局 async_session_factory 指向测试库（与 test_match_offline.py 同一模式）。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.models.notification import Notification
from app.models.user import User
from app.utils.id_gen import gen_user_id


# ============================================================
# 辅助：往测试库插一个用户
# ============================================================
async def _add_user(session, *, completeness: int, remind_at=None) -> str:
    """插入一个用户并返回其 id。"""
    uid = gen_user_id()
    session.add(
        User(
            id=uid,
            name=f"测试用户-{uid[-4:]}",
            user_type="individual",
            profile_completeness=completeness,
            profile_remind_at=remind_at,
        )
    )
    await session.commit()
    return uid


# ============================================================
# 正常路径
# ============================================================
async def test_reminds_user_with_incomplete_profile_and_no_remind(seeded, monkeypatch):
    """完整度 < 100 且从未提醒 → 被提醒，写 notification，刷新 profile_remind_at。

    注意：seeded 库内已自带 2 个待提醒用户（completeness 80/75），因此本用例
    只校验「我新插入的这个用户」被正确处理，而不锁定全局 reminded 总数。
    """
    import app.core.database as db_mod
    from app.scheduler.profile_remind import send_profile_reminders

    monkeypatch.setattr(db_mod, "async_session_factory", seeded.sessionmaker)

    async with seeded.sessionmaker() as db:
        uid = await _add_user(db, completeness=60, remind_at=None)

    result = await send_profile_reminders()

    assert result["task"] == "profile_remind"
    assert result["reminded"] >= 1
    # 新插入的这个用户必须出现在被提醒集合里（无错误）
    assert result.get("errors", []) == []

    async with seeded.sessionmaker() as db:
        # 该用户 notification 表多了一条 profile_remind 记录
        notifs = (
            await db.execute(
                select(Notification).where(Notification.user_id == uid)
            )
        ).scalars().all()
        assert len(notifs) == 1
        assert notifs[0].type == "profile_remind"
        assert notifs[0].title == "画像完善提醒"
        assert "60/100" in notifs[0].content

        # 用户 profile_remind_at 被刷新成近期时间
        user = await db.get(User, uid)
        assert user.profile_remind_at is not None
        assert (datetime.utcnow() - user.profile_remind_at) < timedelta(seconds=10)


async def test_reminds_user_reminded_more_than_24h_ago(seeded, monkeypatch):
    """完整度 < 100 且上次提醒在 24h 之前 → 该用户被再次提醒（profile_remind_at 被刷新）。"""
    import app.core.database as db_mod
    from app.scheduler.profile_remind import send_profile_reminders

    monkeypatch.setattr(db_mod, "async_session_factory", seeded.sessionmaker)

    old_remind_at = datetime.utcnow() - timedelta(hours=25)
    async with seeded.sessionmaker() as db:
        uid = await _add_user(db, completeness=80, remind_at=old_remind_at)

    result = await send_profile_reminders()
    assert result["reminded"] >= 1
    assert result.get("errors", []) == []

    async with seeded.sessionmaker() as db:
        user = await db.get(User, uid)
        # profile_remind_at 被刷新到比 old_remind_at 更近的时间
        assert user.profile_remind_at is not None
        assert user.profile_remind_at > old_remind_at


# ============================================================
# 无需提醒（针对特定用户验证，不锁全局总数）
# ============================================================
async def test_skips_user_with_complete_profile(seeded, monkeypatch):
    """完整度 == 100 的用户：不被提醒，不写 notification，profile_remind_at 不变。"""
    import app.core.database as db_mod
    from app.scheduler.profile_remind import send_profile_reminders

    monkeypatch.setattr(db_mod, "async_session_factory", seeded.sessionmaker)

    async with seeded.sessionmaker() as db:
        uid = await _add_user(db, completeness=100, remind_at=None)

    await send_profile_reminders()

    async with seeded.sessionmaker() as db:
        # 该用户没有任何 notification
        notifs = (
            await db.execute(
                select(Notification).where(Notification.user_id == uid)
            )
        ).scalars().all()
        assert len(notifs) == 0
        # profile_remind_at 仍为 None（未被触碰）
        user = await db.get(User, uid)
        assert user.profile_remind_at is None


async def test_skips_user_reminded_within_24h(seeded, monkeypatch):
    """完整度 < 100 但 24h 内已提醒 → 跳过该用户。"""
    import app.core.database as db_mod
    from app.scheduler.profile_remind import send_profile_reminders

    monkeypatch.setattr(db_mod, "async_session_factory", seeded.sessionmaker)

    recent_remind_at = datetime.utcnow() - timedelta(hours=2)
    async with seeded.sessionmaker() as db:
        uid = await _add_user(db, completeness=50, remind_at=recent_remind_at)

    await send_profile_reminders()

    async with seeded.sessionmaker() as db:
        # 该用户没有任何 notification（被跳过）
        notifs = (
            await db.execute(
                select(Notification).where(Notification.user_id == uid)
            )
        ).scalars().all()
        assert len(notifs) == 0
        # profile_remind_at 保持原值未被刷新
        user = await db.get(User, uid)
        assert user.profile_remind_at == recent_remind_at
