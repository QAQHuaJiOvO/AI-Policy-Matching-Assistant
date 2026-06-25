"""企业 API"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.exceptions import EnterpriseNotFoundError, NotFoundError
from app.core.embedding_client import get_embedding_client
from app.core.enterprise_data_service import get_enterprise_data_service
from app.core.vector_store import get_vector_store
from app.schemas.enterprise import (
    EnterpriseCreateRequest,
    EnterpriseCreateResponse,
    EnterpriseResponse,
    EnterpriseUpdateRequest,
)
from app.schemas.match import MatchResponse
from app.services.matcher.match_pipeline import MatchPipeline, trigger_recalc
from app.services.profile.profile_service import ProfileService

router = APIRouter(prefix="/enterprises", tags=["企业"])


@router.post("", response_model=EnterpriseCreateResponse)
async def create_enterprise(
    req: EnterpriseCreateRequest,
    db: AsyncSession = Depends(get_db),
):
    """添加企业（自动同步工商数据）"""
    service = ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    try:
        enterprise, sync_info = await service.create_enterprise(
            user_id=req.user_id,
            name=req.name,
            credit_code=req.credit_code,
        )
    except EnterpriseNotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)

    await db.flush()

    return EnterpriseCreateResponse(
        enterprise_id=enterprise.enterprise_id,
        user_id=enterprise.user_id,
        name=enterprise.name,
        auto_synced={
            "legal_rep": enterprise.legal_rep,
            "reg_capital": enterprise.reg_capital,
            "establish_date": enterprise.establish_date,
            "operating_years": enterprise.operating_years,
            "industry_code": enterprise.industry_code,
            "industry_name": enterprise.industry_name,
            "industry_tags": enterprise.industry_tags,
            "reg_address": enterprise.reg_address,
        },
        profile_completeness=sync_info.get("completeness", 0)
        if "completeness" in sync_info
        else _get_completeness(db, enterprise.user_id),
        suggestions=sync_info.get("suggestions", []),
    )


@router.get("/{enterprise_id}", response_model=EnterpriseResponse)
async def get_enterprise(
    enterprise_id: str,
    db: AsyncSession = Depends(get_db),
):
    """获取企业画像"""
    service = ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    try:
        ent = await service.get_enterprise(enterprise_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)
    return EnterpriseResponse.model_validate(ent)


@router.put("/{enterprise_id}", response_model=EnterpriseResponse)
async def update_enterprise(
    enterprise_id: str,
    req: EnterpriseUpdateRequest,
    db: AsyncSession = Depends(get_db),
):
    """更新企业补充信息"""
    service = ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    try:
        ent, info = await service.update_enterprise(
            enterprise_id, req.model_dump(exclude_none=True)
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)

    # 显式提交画像变更，再异步触发后台重算落库（不阻塞本次响应）。
    # 必须先 commit：后台重算用独立 session，未提交读不到新画像。
    await db.commit()
    trigger_recalc(ent.user_id)
    return EnterpriseResponse.model_validate(ent)


@router.get("/{enterprise_id}/recommendations", response_model=MatchResponse)
async def get_recommendations(
    enterprise_id: str,
    top_k: int = 20,
    db: AsyncSession = Depends(get_db),
):
    """获取企业政策推荐"""
    service = ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    try:
        ent = await service.get_enterprise(enterprise_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)

    pipeline = MatchPipeline(db=db)
    result = await pipeline.match_realtime(
        user_type="enterprise",
        profile=pipeline._enterprise_to_dict(ent),
        top_k=top_k,
        user_id=ent.user_id,
    )
    return MatchResponse(**result)


async def _get_completeness(db: AsyncSession, user_id: str) -> int:
    """辅助：获取用户完整度"""
    from app.models.user import User

    user = await db.get(User, user_id)
    return user.profile_completeness if user else 0
