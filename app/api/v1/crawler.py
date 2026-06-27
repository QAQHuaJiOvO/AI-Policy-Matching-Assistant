"""政策采集 API

提供：
- GET  /api/v1/crawler/sources      列出 YAML 配置的所有源
- POST /api/v1/crawler/run          触发采集（可指定单源 + 单源上限）
"""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.crawler import (
    CrawlResultItem,
    CrawlRunRequest,
    CrawlRunResponse,
    PolicySourceResponse,
)
from app.services.crawler import CrawlerService, load_sources

router = APIRouter(prefix="/crawler", tags=["政策采集"])


@router.get("/sources", response_model=List[PolicySourceResponse])
async def list_sources():
    """列出所有已配置的政策源"""
    sources = load_sources()
    return [
        PolicySourceResponse(
            name=s.name,
            target_audience=s.target_audience,
            level=s.level,
            region_code=s.region_code,
            region_name=s.region_name,
            base_url=s.base_url,
            list_url=s.list_url,
            requires_js=s.requires_js,
        )
        for s in sources
    ]


@router.post("/run", response_model=List[CrawlRunResponse])
async def run_crawler(
    body: Optional[CrawlRunRequest] = None,
    _current_user: User = Depends(get_current_user),  # 管理操作，需登录
    db: AsyncSession = Depends(get_db),
):
    """触发采集。body 可指定 source_name 和 max_per_source。"""
    body = body or CrawlRunRequest()
    service = CrawlerService(db)
    results = await service.run_all(
        source_name=body.source_name,
        max_per_source=body.max_per_source,
    )

    return [
        CrawlRunResponse(
            source_name=r.source_name,
            total_fetched=r.total_fetched,
            new_written=r.new_written,
            skipped_duplicate=r.skipped_duplicate,
            skipped_invalid=r.skipped_invalid,
            failed=r.failed,
            items=[
                CrawlResultItem(
                    title=it.title,
                    source_url=it.source_url,
                    doc_number=it.doc_number,
                    publish_date=str(it.publish_date) if it.publish_date else None,
                    status=it.status,
                    policy_id=it.policy_id,
                    message=it.message,
                )
                for it in r.items
            ],
        )
        for r in results
    ]
