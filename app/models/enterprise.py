"""企业表 ORM（对应文档 9.1.3）

包含：
- 自动同步字段（工商 API 获取）
- 用户补充字段（资质/营收/专利等）
- 匹配用字段（vector_id / summary_text）
"""

from __future__ import annotations

from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, StringArray, TimestampMixin


class Enterprise(Base, TimestampMixin):
    """企业画像"""

    __tablename__ = "enterprises"

    enterprise_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id"), nullable=False, index=True
    )
    credit_code: Mapped[Optional[str]] = mapped_column(
        String(50), unique=True, nullable=True
    )
    name: Mapped[str] = mapped_column(String(300), nullable=False)

    # ---- 自动同步字段（工商 API） ----
    legal_rep: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    reg_capital: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    establish_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    operating_years: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    reg_address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    industry_code: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, index=True)
    industry_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    industry_tags: Mapped[Optional[List[str]]] = mapped_column(StringArray, nullable=True)
    enterprise_status: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)

    # ---- 用户补充字段 ----
    revenue_estimate: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    employee_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    scale_level: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    is_above_designated: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    qualifications: Mapped[Optional[List[str]]] = mapped_column(StringArray, nullable=True)
    invention_patents: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    rd_ratio: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    business_scope_detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ---- 匹配用字段 ----
    vector_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    summary_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ---- 同步信息 ----
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    data_source: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    def __repr__(self) -> str:
        return f"<Enterprise {self.enterprise_id} {self.name}>"
