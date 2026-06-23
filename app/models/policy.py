"""政策表 ORM（对应文档 9.1.2）

关键字段 parse_result 存储模块02 LLM 拆解后的结构化 JSON。
本 demo 中 parse_result 由种子数据手工预填。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, List, Optional

from sqlalchemy import Date, DateTime, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, JSONB, StringArray, TimestampMixin


class Policy(Base, TimestampMixin):
    """政府政策"""

    __tablename__ = "policies"

    policy_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    doc_number: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    department: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    publish_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    effective_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    level: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    region_code: Mapped[Optional[str]] = mapped_column(String(10), nullable=True, index=True)
    region_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    source_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    content_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ---- AI 拆解结果（核心字段） ----
    parse_result: Mapped[Optional[Any]] = mapped_column(JSONB, nullable=True)
    parse_status: Mapped[str] = mapped_column(
        String(20), default="parsed", nullable=False
    )
    parse_confidence: Mapped[Optional[float]] = mapped_column(Numeric(3, 2), nullable=True)
    parsed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    parse_model: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    # ---- 标签和分类 ----
    target_audience: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, index=True
    )  # 'enterprise' / 'individual'
    policy_types: Mapped[Optional[List[str]]] = mapped_column(StringArray, nullable=True)
    tags: Mapped[Optional[List[str]]] = mapped_column(StringArray, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)

    def __repr__(self) -> str:
        return f"<Policy {self.policy_id} {self.title[:30]}>"
