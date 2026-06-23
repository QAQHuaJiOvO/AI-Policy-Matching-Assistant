"""个人表 ORM（对应文档 9.1.4）

地域/学历/就业/住房/家庭/特殊身份/收入等全维度画像。
"""

from __future__ import annotations

from datetime import date
from typing import List, Optional

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, StringArray, TimestampMixin


class Individual(Base, TimestampMixin):
    """个人画像"""

    __tablename__ = "individuals"

    individual_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id"), nullable=False, index=True
    )

    # ---- 基础信息 ----
    name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    id_card_hash: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    gender: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    birth_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # ---- 地域 ----
    hukou_region_code: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    hukou_region_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    hukou_type: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    current_region_code: Mapped[Optional[str]] = mapped_column(
        String(10), nullable=True, index=True
    )
    current_region_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    # ---- 学历/技能 ----
    education: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, index=True)
    graduation_school: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    graduation_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    major: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    professional_titles: Mapped[Optional[List[str]]] = mapped_column(StringArray, nullable=True)
    skill_certificates: Mapped[Optional[List[str]]] = mapped_column(StringArray, nullable=True)

    # ---- 就业状态 ----
    employment_status: Mapped[Optional[str]] = mapped_column(
        String(30), nullable=True, index=True
    )
    employer_name: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    employer_type: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    occupation: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    monthly_income: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    annual_income: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    social_security_years: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # ---- 家庭情况 ----
    marital_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    dependents_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    has_children: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    children_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # ---- 住房情况 ----
    housing_type: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    has_house_in_city: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)

    # ---- 特殊身份 ----
    special_identities: Mapped[Optional[List[str]]] = mapped_column(StringArray, nullable=True)

    # ---- 补充 ----
    other_info: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ---- 匹配用 ----
    vector_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    summary_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:
        return f"<Individual {self.individual_id} {self.name}>"
