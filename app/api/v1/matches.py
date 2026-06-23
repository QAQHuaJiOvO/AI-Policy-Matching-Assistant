"""匹配 API"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.exceptions import NotFoundError
from app.schemas.match import MatchResponse, RealtimeMatchRequest, MatchResultResponse
from app.services.matcher.match_pipeline import MatchPipeline

router = APIRouter(prefix="/match", tags=["匹配"])


@router.post("/realtime", response_model=MatchResponse)
async def realtime_match(
    req: RealtimeMatchRequest,
    db: AsyncSession = Depends(get_db),
):
    """实时匹配（无需先保存画像）

    用户传入画像信息（字段可部分填写），即时返回匹配结果。
    对应文档 10.2 实时匹配 API。
    """
    pipeline = MatchPipeline(db=db)
    result = await pipeline.match_realtime(
        user_type=req.user_type,
        profile=req.profile,
        top_k=req.top_k,
        user_id=req.user_id,
    )
    return MatchResponse(**result)


@router.get("/{match_id}", response_model=MatchResultResponse)
async def get_match(
    match_id: str,
    db: AsyncSession = Depends(get_db),
):
    """获取匹配详情"""
    from app.models.match_result import MatchResult

    match = await db.get(MatchResult, match_id)
    if not match:
        raise HTTPException(status_code=404, detail=f"匹配记录不存在: {match_id}")

    # 补充政策标题
    from app.models.policy import Policy

    policy = await db.get(Policy, match.policy_id)
    policy_title = policy.title if policy else ""

    return MatchResultResponse(
        match_id=match.match_id,
        user_id=match.user_id,
        entity_id=match.entity_id,
        policy_id=match.policy_id,
        policy_title=policy_title,
        match_score=match.match_score or 0,
        match_level=match.match_level or "",
        recommendation=match.recommendation or "",
        condition_analysis=match.condition_analysis or [],
        support_summary=match.support_summary or "",
        risk_notes=match.risk_notes or [],
        application_deadline=match.application_deadline,
        days_remaining=match.days_remaining,
    )
