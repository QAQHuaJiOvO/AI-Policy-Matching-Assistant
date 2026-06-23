"""用户 API"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.exceptions import NotFoundError
from app.schemas.user import UserRegisterRequest, UserResponse
from app.services.profile.profile_service import ProfileService
from app.core.embedding_client import get_embedding_client
from app.core.enterprise_data_service import get_enterprise_data_service
from app.core.vector_store import get_vector_store

router = APIRouter(prefix="/users", tags=["用户"])


@router.post("/register", response_model=UserResponse)
async def register_user(
    req: UserRegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    """注册用户"""
    service = ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    user = await service.create_user(
        name=req.name,
        phone=req.phone,
        region_code=req.region_code,
        user_type=req.user_type,
    )
    await db.flush()
    return UserResponse.model_validate(user)


@router.get("/me", response_model=UserResponse)
async def get_current_user(
    user_id: str,
    db: AsyncSession = Depends(get_db),
):
    """获取当前用户信息（通过 user_id 查询）"""
    service = ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    try:
        user = await service.get_user(user_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)
    return UserResponse.model_validate(user)
