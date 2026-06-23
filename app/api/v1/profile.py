"""画像 API"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.exceptions import NotFoundError
from app.schemas.profile import CompletenessResponse, GuideResponse
from app.services.profile.profile_guide_service import ProfileGuideService
from app.services.profile.profile_service import ProfileService
from app.core.embedding_client import get_embedding_client
from app.core.enterprise_data_service import get_enterprise_data_service
from app.core.vector_store import get_vector_store

router = APIRouter(prefix="/profile", tags=["画像"])


@router.get("/completeness", response_model=CompletenessResponse)
async def get_completeness(
    user_id: str = Query(..., description="用户ID"),
    db: AsyncSession = Depends(get_db),
):
    """获取画像完整度"""
    service = ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    try:
        result = await service.get_completeness(user_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)

    return CompletenessResponse(**result)


@router.get("/guide", response_model=GuideResponse)
async def get_guide(
    user_id: str = Query(..., description="用户ID"),
    db: AsyncSession = Depends(get_db),
):
    """画像完善引导"""
    service = ProfileGuideService(db=db)
    try:
        result = await service.get_next_steps(user_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)

    return GuideResponse(**result)
