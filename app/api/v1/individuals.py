"""个人 API"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.exceptions import NotFoundError
from app.core.embedding_client import get_embedding_client
from app.core.enterprise_data_service import get_enterprise_data_service
from app.core.vector_store import get_vector_store
from app.models.individual import Individual
from app.models.user import User
from app.schemas.individual import (
    IndividualCreateRequest,
    IndividualListResponse,
    IndividualResponse,
    IndividualUpdateRequest,
)
from app.schemas.match import MatchResponse
from app.services.matcher.match_pipeline import MatchPipeline, trigger_recalc
from app.services.profile.profile_service import ProfileService

router = APIRouter(prefix="/individuals", tags=["个人"])


@router.get("", response_model=IndividualListResponse)
async def list_individuals(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(20, ge=1, le=100, description="每页条数，1-100"),
    keyword: Optional[str] = Query(None, description="姓名关键词（模糊匹配）"),
    user_id: Optional[str] = Query(None, description="关联用户ID过滤"),
    db: AsyncSession = Depends(get_db),
):
    """个人列表（分页 + 姓名筛选 + 用户过滤，按创建时间倒序）

    Individual.name 可空：传 keyword 时 name 为 NULL 的行会被自动排除
    （SQL NULL LIKE 结果非 true），即期望行为，无需额外判空。
    """
    stmt = select(Individual)
    if keyword:
        stmt = stmt.where(Individual.name.contains(keyword))
    if user_id:
        stmt = stmt.where(Individual.user_id == user_id)

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await db.execute(count_stmt)).scalar() or 0

    stmt = (
        stmt.order_by(Individual.created_at.desc(), Individual.individual_id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await db.execute(stmt)).scalars().all()

    return IndividualListResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[IndividualResponse.model_validate(i) for i in rows],
    )


@router.post("", response_model=IndividualResponse)
async def create_individual(
    req: IndividualCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """创建个人档案（需登录；忽略请求体 user_id，归属当前登录用户）"""
    service = ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    ind, info = await service.create_individual(
        user_id=current_user.id,  # 鉴权后强制归属当前用户，忽略请求体 user_id
        profile_data=req.model_dump(exclude_none=True),
    )
    await db.flush()
    return IndividualResponse.model_validate(ind)


@router.get("/{individual_id}", response_model=IndividualResponse)
async def get_individual(
    individual_id: str,
    db: AsyncSession = Depends(get_db),
):
    """获取个人画像"""
    service = ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    try:
        ind = await service.get_individual(individual_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)
    return IndividualResponse.model_validate(ind)


@router.put("/{individual_id}", response_model=IndividualResponse)
async def update_individual(
    individual_id: str,
    req: IndividualUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """更新个人档案（需登录 + 归属校验：仅限本人画像）"""
    service = ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    # 归属校验：只能改自己的个人画像
    try:
        existing = await service.get_individual(individual_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)
    if existing.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="无权修改该个人画像")
    try:
        ind, info = await service.update_individual(
            individual_id, req.model_dump(exclude_none=True)
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)

    # 显式提交画像变更，再异步触发后台重算落库（不阻塞本次响应）。
    await db.commit()
    trigger_recalc(ind.user_id)
    return IndividualResponse.model_validate(ind)


@router.get("/{individual_id}/recommendations", response_model=MatchResponse)
async def get_recommendations(
    individual_id: str,
    top_k: int = 20,
    db: AsyncSession = Depends(get_db),
):
    """获取个人政策推荐"""
    service = ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    try:
        ind = await service.get_individual(individual_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)

    pipeline = MatchPipeline(db=db)
    result = await pipeline.match_realtime(
        user_type="individual",
        profile=pipeline._individual_to_dict(ind),
        top_k=top_k,
        user_id=ind.user_id,
    )
    return MatchResponse(**result)
