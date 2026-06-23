"""用户基础表 ORM（对应文档 9.1.1）"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class User(Base, TimestampMixin):
    """用户基础信息

    一个 User 关联一个 Enterprise 或一个 Individual（通过 user_type 区分）。
    """

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    region_code: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    user_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # 'enterprise' / 'individual'
    profile_completeness: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    profile_remind_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    last_login_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )

    def __repr__(self) -> str:
        return f"<User {self.id} type={self.user_type} completeness={self.profile_completeness}>"
