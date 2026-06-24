"""匹配 Schema"""

from __future__ import annotations

from datetime import date
from typing import Any, List, Optional

from pydantic import BaseModel, Field


class ConditionAnalysis(BaseModel):
    """单条条件分析"""

    condition: str = Field(..., description="条件名称，如 '行业要求'")
    policy_requirement: str = Field(..., description="政策要求")
    entity_status: str = Field(..., description="用户/企业当前状态")
    met: bool = Field(..., description="是否满足")
    explanation: str = Field("", description="解释说明")


class MatchItem(BaseModel):
    """单条匹配结果"""

    policy_id: str
    policy_title: str = ""
    match_score: int = 0
    match_level: str = ""
    recommendation: str = ""
    condition_analysis: List[dict[str, Any]] = Field(default_factory=list)
    support_summary: str = ""
    risk_notes: List[str] = Field(default_factory=list)
    application_deadline: Optional[date] = None
    days_remaining: Optional[int] = None
    department: str = ""
    region_name: str = ""
    publish_year: Optional[int] = None
    level: str = ""


class MatchResultResponse(MatchItem):
    """匹配结果（含 match_id）"""

    match_id: Optional[str] = None
    user_id: Optional[str] = None
    entity_id: Optional[str] = None


class RealtimeMatchRequest(BaseModel):
    """实时匹配请求（无需先保存画像）"""

    user_type: str = Field(..., description="enterprise / individual")
    profile: dict = Field(..., description="画像信息（字段可部分填写）")
    top_k: int = Field(20, description="返回结果数")
    user_id: Optional[str] = None


class MatchResponse(BaseModel):
    """匹配响应"""

    total: int = 0
    items: List[MatchItem] = Field(default_factory=list)
    suggestions: List[str] = Field(default_factory=list)
    used_llm_backend: str = ""
    used_embedding_backend: str = ""


class MatchTaskResponse(BaseModel):
    """匹配任务提交响应（异步任务化）"""

    task_id: str = ""
    status: str = "pending"  # pending/running/done/failed
    result: Optional[MatchResponse] = None  # Redis 不可用同步降级时直接携带


class MatchTaskStatusResponse(BaseModel):
    """匹配任务状态查询响应（轮询 / 断线重连兜底）"""

    task_id: str
    status: str  # pending/running/done/failed
    result: Optional[MatchResponse] = None  # done 时携带
    error: str = ""  # failed 时携带


class MatchListResponse(BaseModel):
    """匹配列表"""

    total: int
    items: List[MatchResultResponse]
