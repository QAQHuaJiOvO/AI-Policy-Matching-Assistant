"""匹配结果表 ORM（对应文档 9.1.5）"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, List, Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, JSONB, StringArray, TimestampMixin


class MatchResult(Base, TimestampMixin):
    """政策匹配结果"""

    __tablename__ = "match_results"

    match_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id"), nullable=False, index=True
    )
    user_type: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    entity_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    policy_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("policies.policy_id"), nullable=False
    )

    # ---- 匹配指标 ----
    match_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    match_level: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    recommendation: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    # ---- 条件分析（核心可解释字段） ----
    condition_analysis: Mapped[Optional[Any]] = mapped_column(JSONB, nullable=True)
    support_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    risk_notes: Mapped[Optional[List[str]]] = mapped_column(StringArray, nullable=True)

    # ---- 申报信息 ----
    application_deadline: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    days_remaining: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # ---- 通知状态 ----
    notified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def __repr__(self) -> str:
        return (
            f"<MatchResult {self.match_id} "
            f"score={self.match_score} level={self.match_level}>"
        )
