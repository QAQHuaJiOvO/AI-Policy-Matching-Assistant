"""画像 Schema"""

from __future__ import annotations

from typing import List

from pydantic import BaseModel, Field


class DimensionDetail(BaseModel):
    """画像完整度维度详情"""

    name: str = Field(..., description="维度名称")
    label: str = Field(..., description="可读标签")
    weight: int = Field(..., description="满分权重")
    score: int = Field(..., description="实际得分")
    filled: bool = Field(..., description="是否已填写")
    missing_fields: List[str] = Field(default_factory=list)


class CompletenessResponse(BaseModel):
    """画像完整度响应"""

    profile_type: str
    total_score: int
    max_score: int = 100
    dimensions: List[DimensionDetail] = Field(default_factory=list)
    suggestions: List[str] = Field(default_factory=list)


class GuideStep(BaseModel):
    """画像完善引导步骤"""

    field: str
    label: str
    benefit: str = Field("", description="填写后的收益")
    priority: str = Field("medium", description="high / medium / low")


class GuideResponse(BaseModel):
    """画像引导响应"""

    profile_type: str
    completeness: int
    steps: List[GuideStep] = Field(default_factory=list)
