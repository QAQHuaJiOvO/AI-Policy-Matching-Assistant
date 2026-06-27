"""政策采集 Schema"""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class PolicySourceResponse(BaseModel):
    """源配置响应"""

    name: str
    target_audience: str
    level: Optional[str] = None
    region_code: Optional[str] = None
    region_name: Optional[str] = None
    base_url: Optional[str] = None
    list_url: Optional[str] = None
    requires_js: bool = False
    enabled: bool = True

    model_config = {"from_attributes": True}


class CrawlResultItem(BaseModel):
    """单条采集结果"""

    title: str
    source_url: Optional[str] = None
    doc_number: Optional[str] = None
    publish_date: Optional[str] = None
    status: str  # new / skipped / failed
    policy_id: Optional[str] = None
    message: Optional[str] = None


class CrawlRunResponse(BaseModel):
    """单源运行结果"""

    source_name: str
    total_fetched: int = 0
    new_written: int = 0
    skipped_duplicate: int = 0
    skipped_invalid: int = 0
    failed: int = 0
    items: List[CrawlResultItem] = Field(default_factory=list)


class CrawlRunRequest(BaseModel):
    """触发采集请求"""

    source_name: Optional[str] = None
    max_per_source: Optional[int] = Field(None, ge=1, le=100)
