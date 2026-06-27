"""用户基础表 ORM（对应文档 9.1.1）"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class User(Base, TimestampMixin):
    """用户基础信息

    一个 User 关联一个 Enterprise 或一个 Individual（通过 user_type 区分）。
    """

    __tablename__ = "users"

    __table_args__ = (
        # 部分唯一索引：phone / email 非空时唯一，允许存量/匿名 NULL 共存。
        # 双库标注：PG 用 postgresql_where，SQLite 用 sqlite_where（3.8+ 支持部分索引）。
        Index(
            "ix_users_phone_unique",
            "phone",
            unique=True,
            sqlite_where=text("phone IS NOT NULL"),
            postgresql_where=text("phone IS NOT NULL"),
        ),
        Index(
            "ix_users_email_unique",
            "email",
            unique=True,
            sqlite_where=text("email IS NOT NULL"),
            postgresql_where=text("email IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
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
    # 密码哈希（bcrypt）。NULL 表示从未设置密码（存量用户/匿名），不能用于登录。
    password_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    def __repr__(self) -> str:
        return f"<User {self.id} type={self.user_type} completeness={self.profile_completeness}>"
