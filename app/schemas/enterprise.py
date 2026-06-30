"""企业 Schema"""

from __future__ import annotations

from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class EnterpriseCreateRequest(BaseModel):
    """添加企业请求（名称或信用代码二选一）"""

    name: Optional[str] = Field(None, description="企业名称")
    credit_code: Optional[str] = Field(None, description="统一社会信用代码")
    user_id: Optional[str] = Field(None, description="关联用户ID（可选，未传则自动创建）")


class EnterpriseUpdateRequest(BaseModel):
    """更新企业补充信息"""

    revenue_estimate: Optional[str] = Field(None, description="营收区间，如 '50亿-100亿'")
    employee_count: Optional[int] = Field(None, description="员工人数")
    scale_level: Optional[str] = Field(None, description="大型/中型/小型/微型")
    is_above_designated: Optional[bool] = Field(None, description="是否规上企业")
    qualifications: Optional[List[str]] = Field(None, description="资质列表")
    invention_patents: Optional[int] = Field(None, description="发明专利数")
    rd_ratio: Optional[str] = Field(None, description="研发投入占比")
    business_scope_detail: Optional[str] = Field(None, description="经营细节补充")


class EnterpriseResponse(BaseModel):
    """企业画像响应"""

    enterprise_id: str
    user_id: str
    credit_code: Optional[str] = None
    name: str

    # 自动同步
    legal_rep: Optional[str] = None
    reg_capital: Optional[int] = None
    establish_date: Optional[date] = None
    operating_years: Optional[int] = None
    reg_address: Optional[str] = None
    industry_code: Optional[str] = None
    industry_name: Optional[str] = None
    industry_tags: Optional[List[str]] = None
    enterprise_status: Optional[str] = None

    # 用户补充
    revenue_estimate: Optional[str] = None
    employee_count: Optional[int] = None
    scale_level: Optional[str] = None
    is_above_designated: Optional[bool] = None
    qualifications: Optional[List[str]] = None
    invention_patents: Optional[int] = None
    rd_ratio: Optional[str] = None
    business_scope_detail: Optional[str] = None

    # 匹配
    vector_id: Optional[str] = None
    summary_text: Optional[str] = None

    last_synced_at: Optional[datetime] = None
    data_source: Optional[str] = None

    model_config = {"from_attributes": True}


class EnterpriseCreateResponse(BaseModel):
    """添加企业响应（含同步结果和建议）"""

    enterprise_id: str
    user_id: str
    name: str
    auto_synced: dict = Field(default_factory=dict, description="已同步的工商数据")
    profile_completeness: int = Field(0, description="当前画像完整度")
    suggestions: List[str] = Field(default_factory=list, description="下一步建议")


class EnterpriseListResponse(BaseModel):
    """企业列表分页响应"""

    total: int
    page: int = 1
    page_size: int = 20
    items: List[EnterpriseResponse] = Field(default_factory=list)


class EnterpriseLookupResponse(BaseModel):
    """企业工商信息查询响应（前端「自动拉取」预览用）

    found=False 表示未查到（博查失败/无匹配），前端应提示用户手填。
    工商核心字段可回填表单；scale_level 等补充字段仅作预览参考，不自动落库。
    """

    found: bool = Field(False, description="是否拉取到工商信息")
    name: Optional[str] = None
    credit_code: Optional[str] = None
    legal_rep: Optional[str] = None
    reg_capital: Optional[int] = Field(None, description="注册资本（元）")
    establish_date: Optional[date] = None
    operating_years: Optional[int] = None
    reg_address: Optional[str] = None
    industry_code: Optional[str] = None
    industry_name: Optional[str] = None
    industry_tags: List[str] = Field(default_factory=list)
    enterprise_status: Optional[str] = None
    business_scope: Optional[str] = None
    # 预览参考字段（本次不自动落库，供用户在弹窗里参考/手动补到表单）
    scale_level: Optional[str] = None
    qualifications: List[str] = Field(default_factory=list)
    employee_count: Optional[int] = None
    revenue_estimate: Optional[str] = None
    data_source: Optional[str] = None
