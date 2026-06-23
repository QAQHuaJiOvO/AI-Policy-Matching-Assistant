"""政策 API"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.exceptions import NotFoundError
from app.models.policy import Policy
from app.schemas.policy import PolicyListResponse, PolicyResponse

router = APIRouter(prefix="/policies", tags=["政策"])


@router.get("", response_model=PolicyListResponse)
async def list_policies(
    target_audience: Optional[str] = Query(None, description="enterprise/individual"),
    level: Optional[str] = Query(None, description="国家级/省级/市级"),
    status: str = Query("active"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    keyword: Optional[str] = Query(None, description="标题关键词"),
    db: AsyncSession = Depends(get_db),
):
    """政策列表（分页+筛选）"""
    stmt = select(Policy)

    if target_audience:
        stmt = stmt.where(Policy.target_audience == target_audience)
    if level:
        stmt = stmt.where(Policy.level == level)
    if status:
        stmt = stmt.where(Policy.status == status)
    if keyword:
        stmt = stmt.where(Policy.title.contains(keyword))

    # 总数
    count_stmt = select(func.count()).select_from(stmt.subquery())
    total_result = await db.execute(count_stmt)
    total = total_result.scalar() or 0

    # 分页
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(stmt)
    policies = result.scalars().all()

    return PolicyListResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[PolicyResponse.model_validate(p) for p in policies],
    )


@router.get("/{policy_id}", response_model=PolicyResponse)
async def get_policy(
    policy_id: str,
    db: AsyncSession = Depends(get_db),
):
    """政策详情（含拆解结果）"""
    policy = await db.get(Policy, policy_id)
    if not policy:
        raise HTTPException(status_code=404, detail=f"政策不存在: {policy_id}")
    return PolicyResponse.model_validate(policy)
