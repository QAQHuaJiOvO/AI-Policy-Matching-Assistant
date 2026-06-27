"""政策拆解 API

提供：
- GET  /api/v1/parser/pending   列出 parse_status='pending_parse' 政策
- POST /api/v1/parser/run       触发拆解
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.parser import (
    ParsePendingItem,
    ParsePendingResponse,
    ParseRunRequest,
    ParseRunResponse,
)
from app.services.parser import ParsePipeline

router = APIRouter(prefix="/parser", tags=["政策拆解"])


@router.get("/pending", response_model=ParsePendingResponse)
async def list_pending(
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
):
    """列出待拆解政策"""
    pipeline = ParsePipeline(db)
    policies = await pipeline.list_pending(limit=limit)
    return ParsePendingResponse(
        total_pending=len(policies),
        items=[
            ParsePendingItem(
                policy_id=p.policy_id,
                title=p.title,
                source_url=p.source_url,
            )
            for p in policies
        ],
    )


@router.post("/run", response_model=ParseRunResponse)
async def run_parser(
    body: ParseRunRequest = ParseRunRequest(),
    _current_user: User = Depends(get_current_user),  # 管理操作，需登录
    db: AsyncSession = Depends(get_db),
):
    """触发拆解"""
    pipeline = ParsePipeline(db)
    result = await pipeline.run(policy_id=body.policy_id, limit=body.limit)
    return ParseRunResponse(**result)
