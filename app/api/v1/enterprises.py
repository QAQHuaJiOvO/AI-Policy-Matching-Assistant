"""企业 API"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.exceptions import EnterpriseNotFoundError, NotFoundError
from app.core.embedding_client import get_embedding_client
from app.core.enterprise_data_service import get_enterprise_data_service
from app.core.vector_store import get_vector_store
from app.models.enterprise import Enterprise
from app.models.user import User
from app.schemas.enterprise import (
    EnterpriseCreateRequest,
    EnterpriseCreateResponse,
    EnterpriseListResponse,
    EnterpriseLookupResponse,
    EnterpriseResponse,
    EnterpriseUpdateRequest,
)
from app.schemas.match import MatchResponse
from app.services.matcher.match_pipeline import MatchPipeline, trigger_recalc
from app.services.profile.profile_service import ProfileService

router = APIRouter(prefix="/enterprises", tags=["企业"])

logger = logging.getLogger(__name__)


@router.get("", response_model=EnterpriseListResponse)
async def list_enterprises(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(20, ge=1, le=100, description="每页条数，1-100"),
    keyword: Optional[str] = Query(None, description="企业名称关键词（模糊匹配）"),
    user_id: Optional[str] = Query(None, description="关联用户ID过滤"),
    db: AsyncSession = Depends(get_db),
):
    """企业列表（分页 + 名称筛选 + 用户过滤，按创建时间倒序）"""
    stmt = select(Enterprise)
    if keyword:
        stmt = stmt.where(Enterprise.name.contains(keyword))
    if user_id:
        stmt = stmt.where(Enterprise.user_id == user_id)

    # 总数
    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await db.execute(count_stmt)).scalar() or 0

    # 分页（确定性排序：created_at 倒序，主键兜底保证分页跨查询稳定）
    stmt = (
        stmt.order_by(Enterprise.created_at.desc(), Enterprise.enterprise_id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await db.execute(stmt)).scalars().all()

    return EnterpriseListResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[EnterpriseResponse.model_validate(e) for e in rows],
    )


@router.get("/lookup", response_model=EnterpriseLookupResponse)
async def lookup_enterprise(
    name: Optional[str] = Query(None, description="企业名称"),
    credit_code: Optional[str] = Query(None, description="统一社会信用代码"),
):
    """查询企业工商信息（博查 AI，前端「自动拉取」预览用）

    开放接口（无需登录）：遵循项目「读接口开放」约定，匹配页匿名也可用。
    name / credit_code 二选一，信用代码优先；查不到返回 found=False（不报错），
    前端据此提示用户手填。
    """
    name = name.strip() if name else None
    credit_code = credit_code.strip() if credit_code else None
    if not name and not credit_code:
        raise HTTPException(
            status_code=400, detail="请提供企业名称或统一社会信用代码"
        )

    service = get_enterprise_data_service()
    try:
        if credit_code:
            data = await service.lookup_by_credit_code(credit_code)
        else:
            data = await service.lookup_by_name(name)
    except EnterpriseNotFoundError as e:
        logger.info("企业工商信息未命中: %s", e.query)
        return EnterpriseLookupResponse(found=False)

    return EnterpriseLookupResponse.model_validate({**data, "found": True})


@router.post("", response_model=EnterpriseCreateResponse)
async def create_enterprise(
    req: EnterpriseCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """添加企业（自动同步工商数据）

    需登录；忽略请求体 user_id，企业归属当前登录用户。
    """
    service = ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    try:
        enterprise, sync_info = await service.create_enterprise(
            user_id=current_user.id,  # 鉴权后强制归属当前用户，忽略请求体 user_id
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
        else await _get_completeness(db, enterprise.user_id),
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
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """更新企业补充信息（需登录 + 归属校验：仅限本人企业）"""
    service = ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    # 归属校验：只能改自己的企业画像
    try:
        existing = await service.get_enterprise(enterprise_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)
    if existing.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="无权修改该企业画像")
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
