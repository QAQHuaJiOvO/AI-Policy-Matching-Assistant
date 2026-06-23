"""政策 Schema"""

from __future__ import annotations

from datetime import date
from typing import Any, List, Optional

from pydantic import BaseModel, Field


class PolicyResponse(BaseModel):
    """政策详情响应"""

    policy_id: str
    title: str
    doc_number: Optional[str] = None
    department: Optional[str] = None
    publish_date: Optional[date] = None
    effective_date: Optional[date] = None
    expiry_date: Optional[date] = None
    level: Optional[str] = None
    region_code: Optional[str] = None
    region_name: Optional[str] = None
    source_url: Optional[str] = None
    content_text: Optional[str] = None

    parse_result: Optional[Any] = None
    parse_status: Optional[str] = None
    parse_confidence: Optional[float] = None

    target_audience: Optional[str] = None
    policy_types: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    status: Optional[str] = None

    model_config = {"from_attributes": True}


class PolicyListResponse(BaseModel):
    """政策列表分页响应"""

    total: int
    page: int = 1
    page_size: int = 20
    items: List[PolicyResponse] = Field(default_factory=list)
