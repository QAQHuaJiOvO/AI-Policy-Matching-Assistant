"""政策拆解 Schema"""

from __future__ import annotations

from typing import Any, List, Optional

from pydantic import BaseModel, Field


class ParsePendingItem(BaseModel):
    policy_id: str
    title: str
    source_url: Optional[str] = None


class ParsePendingResponse(BaseModel):
    total_pending: int
    items: List[ParsePendingItem] = Field(default_factory=list)


class ParseRunRequest(BaseModel):
    policy_id: Optional[str] = None
    limit: int = Field(20, ge=1, le=200)


class ParseRunResponse(BaseModel):
    total: int
    parsed: int
    needs_review: int
    failed: int
    used_backend: Optional[str] = None
    sample_policy_id: Optional[str] = None
    sample_target_audience: Optional[str] = None
    sample_policy_types: List[str] = Field(default_factory=list)
