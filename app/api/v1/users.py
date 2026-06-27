"""用户 API"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.exceptions import NotFoundError
from app.schemas.user import UserResponse
from app.services.profile.profile_service import ProfileService
from app.core.embedding_client import get_embedding_client
from app.core.enterprise_data_service import get_enterprise_data_service
from app.core.vector_store import get_vector_store

router = APIRouter(prefix="/users", tags=["用户"])


@router.post("/register", deprecated=True)
async def register_user():
    """[已废弃] 旧的无密码注册入口。

    该接口会创建无法登录的僵尸用户（无 password_hash），已由
    POST /api/v1/auth/register（手机/邮箱 + 密码）取代。
    """
    raise HTTPException(
        status_code=410,
        detail="该接口已废弃，请使用 POST /api/v1/auth/register 注册（需设置密码）",
    )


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
