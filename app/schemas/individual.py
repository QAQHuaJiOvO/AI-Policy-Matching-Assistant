"""个人 Schema"""

from __future__ import annotations

from datetime import date
from typing import List, Optional

from pydantic import BaseModel, Field


class IndividualCreateRequest(BaseModel):
    """创建个人档案"""

    user_id: Optional[str] = None
    name: Optional[str] = None
    gender: Optional[str] = None
    birth_date: Optional[date] = None
    age: Optional[int] = None

    hukou_region_code: Optional[str] = None
    hukou_region_name: Optional[str] = None
    hukou_type: Optional[str] = None
    current_region_code: Optional[str] = None
    current_region_name: Optional[str] = None

    education: Optional[str] = None
    graduation_school: Optional[str] = None
    graduation_year: Optional[int] = None
    major: Optional[str] = None
    professional_titles: Optional[List[str]] = None
    skill_certificates: Optional[List[str]] = None

    employment_status: Optional[str] = None
    employer_name: Optional[str] = None
    employer_type: Optional[str] = None
    occupation: Optional[str] = None
    monthly_income: Optional[int] = None
    annual_income: Optional[int] = None
    social_security_years: Optional[int] = None

    marital_status: Optional[str] = None
    dependents_count: Optional[int] = None
    has_children: Optional[bool] = None
    children_count: Optional[int] = None

    housing_type: Optional[str] = None
    has_house_in_city: Optional[bool] = None

    special_identities: Optional[List[str]] = None
    other_info: Optional[str] = None


class IndividualUpdateRequest(IndividualCreateRequest):
    """更新个人档案（所有字段可选）"""

    pass


class IndividualResponse(BaseModel):
    """个人画像响应"""

    individual_id: str
    user_id: str
    name: Optional[str] = None
    gender: Optional[str] = None
    birth_date: Optional[date] = None
    age: Optional[int] = None

    hukou_region_code: Optional[str] = None
    hukou_region_name: Optional[str] = None
    hukou_type: Optional[str] = None
    current_region_code: Optional[str] = None
    current_region_name: Optional[str] = None

    education: Optional[str] = None
    graduation_school: Optional[str] = None
    graduation_year: Optional[int] = None
    major: Optional[str] = None
    professional_titles: Optional[List[str]] = None
    skill_certificates: Optional[List[str]] = None

    employment_status: Optional[str] = None
    employer_name: Optional[str] = None
    employer_type: Optional[str] = None
    occupation: Optional[str] = None
    monthly_income: Optional[int] = None
    annual_income: Optional[int] = None
    social_security_years: Optional[int] = None

    marital_status: Optional[str] = None
    dependents_count: Optional[int] = None
    has_children: Optional[bool] = None
    children_count: Optional[int] = None

    housing_type: Optional[str] = None
    has_house_in_city: Optional[bool] = None

    special_identities: Optional[List[str]] = None
    other_info: Optional[str] = None

    vector_id: Optional[str] = None
    summary_text: Optional[str] = None

    model_config = {"from_attributes": True}


class IndividualListResponse(BaseModel):
    """个人列表分页响应"""

    total: int
    page: int = 1
    page_size: int = 20
    items: List[IndividualResponse] = Field(default_factory=list)
