"""政策采集编排服务

串联 backend → dedup → ORM 落库。对应 progress.md 模块01。

流程：
  for source in sources:
      items = await backend.fetch_list(source)
      for item in items:
          if await dedup.is_duplicate(item): continue
          detail = await backend.fetch_detail(source, item)
          if not detail: continue
          policy = Policy(..., status='active', parse_status='pending_parse')
          db.add(policy); await db.flush()
      await asyncio.sleep(CRAWLER_REQUEST_DELAY)
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.policy import Policy
from app.services.crawler.base import PolicyCrawlerBackend, PolicySource
from app.services.crawler.dedup import DedupService
from app.services.crawler.factory import get_crawler_backend
from app.services.crawler.parser import has_direct_benefit, is_valid_policy_title
from app.services.crawler.source_loader import load_sources
from app.utils.id_gen import gen_policy_id

logger = logging.getLogger(__name__)


class CrawlResultItem:
    """单条政策采集结果（运行期 dict，便于序列化）"""

    def __init__(
        self,
        title: str,
        source_url: str,
        doc_number: Optional[str],
        publish_date,
        status: str,  # new / skipped / failed
        policy_id: Optional[str] = None,
        message: Optional[str] = None,
    ):
        self.title = title
        self.source_url = source_url
        self.doc_number = doc_number
        self.publish_date = publish_date
        self.status = status
        self.policy_id = policy_id
        self.message = message

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "source_url": self.source_url,
            "doc_number": self.doc_number,
            "publish_date": str(self.publish_date) if self.publish_date else None,
            "status": self.status,
            "policy_id": self.policy_id,
            "message": self.message,
        }


class CrawlRunResult:
    """单个源的一次运行结果"""

    def __init__(self, source_name: str):
        self.source_name = source_name
        self.total_fetched = 0
        self.new_written = 0
        self.skipped_duplicate = 0
        self.skipped_invalid = 0
        self.skipped_no_benefit = 0
        self.failed = 0
        self.items: list[CrawlResultItem] = []

    def to_dict(self) -> dict:
        return {
            "source_name": self.source_name,
            "total_fetched": self.total_fetched,
            "new_written": self.new_written,
            "skipped_duplicate": self.skipped_duplicate,
            "skipped_invalid": self.skipped_invalid,
            "skipped_no_benefit": self.skipped_no_benefit,
            "failed": self.failed,
            "items": [it.to_dict() for it in self.items],
        }


class CrawlerService:
    """政策采集编排器"""

    def __init__(
        self,
        db: AsyncSession,
        backend: Optional[PolicyCrawlerBackend] = None,
        benefit_filter: bool = True,
    ):
        self.db = db
        self.backend = backend or get_crawler_backend()
        self.dedup = DedupService(db)
        # 利好闸开关：True=落库前用 BENEFIT_KEYWORDS 过滤无直接补贴/福利的政策。
        # 测试标题闸时可传 False 关掉，避免与利好闸相互干扰。
        self.benefit_filter = benefit_filter

    async def run_all(
        self,
        source_name: Optional[str] = None,
        max_per_source: Optional[int] = None,
    ) -> list[CrawlRunResult]:
        """遍历所有源（或指定源）执行采集

        Args:
            source_name: 指定源名称（None=全部）
            max_per_source: 单源最多抓详情数（None=用 settings）
        """
        sources = load_sources()
        if not sources:
            logger.warning("无可用政策源配置")
            return []

        if source_name:
            sources = [s for s in sources if s.name == source_name]
            if not sources:
                logger.warning("未找到源: %s", source_name)
                return []

        cap = max_per_source or settings.CRAWLER_MAX_DETAIL_PER_SOURCE
        results: list[CrawlRunResult] = []
        for source in sources:
            try:
                res = await self._run_source(source, cap)
            except Exception as e:
                logger.exception("源 %s 整体异常: %s", source.name, e)
                res = CrawlRunResult(source.name)
                res.failed = 1
            results.append(res)

        return results

    async def _run_source(
        self, source: PolicySource, max_detail: int
    ) -> CrawlRunResult:
        """处理单个源"""
        result = CrawlRunResult(source.name)

        # Mock 后端不依赖真实 URL，跳过 list_url 检查
        if self.backend.backend_name != "mock" and not source.list_url:
            logger.warning("源 %s list_url 为空，跳过", source.name)
            return result

        try:
            items = await self.backend.fetch_list(source)
        except Exception as e:
            logger.warning("源 %s 列表抓取异常: %s", source.name, e)
            result.failed = 1
            return result

        result.total_fetched = len(items)

        written = 0
        for item in items[: max(0, max_detail)]:
            try:
                if await self.dedup.is_duplicate(item):
                    result.skipped_duplicate += 1
                    result.items.append(
                        CrawlResultItem(
                            title=item.title,
                            source_url=item.url,
                            doc_number=item.doc_number,
                            publish_date=item.publish_date,
                            status="skipped",
                            message="duplicate",
                        )
                    )
                    continue

                detail = await self.backend.fetch_detail(source, item)
                if not detail or not detail.content:
                    result.failed += 1
                    result.items.append(
                        CrawlResultItem(
                            title=item.title,
                            source_url=item.url,
                            doc_number=item.doc_number,
                            publish_date=item.publish_date,
                            status="failed",
                            message="detail empty",
                        )
                    )
                    continue

                # 标题闸：detail.title 非空但无效时回退 item.title；都无效则丢弃。
                # （用 is_valid_policy_title 判定而非 `or`，挡住「非空但坏」的 h1 标题。）
                final_title = (
                    detail.title if is_valid_policy_title(detail.title) else item.title
                )
                if not is_valid_policy_title(final_title):
                    result.skipped_invalid += 1
                    logger.warning(
                        "源 %s 标题无效，丢弃: %r", source.name, final_title
                    )
                    result.items.append(
                        CrawlResultItem(
                            title=final_title,
                            source_url=detail.url or item.url,
                            doc_number=detail.doc_number or item.doc_number,
                            publish_date=detail.publish_date or item.publish_date,
                            status="skipped",
                            message="invalid title",
                        )
                    )
                    continue

                # 利好闸：标题+正文均无补贴/福利关键词 → 跳过（宁缺毋滥，确保采到的
                # 政策对个人/企业有直接帮助）。关键词源自设计 4.2 政策类型分类。
                if self.benefit_filter and not has_direct_benefit(
                    final_title, detail.content
                ):
                    result.skipped_no_benefit += 1
                    logger.info(
                        "源 %s 无直接补贴/福利关键词，丢弃: %r",
                        source.name,
                        final_title,
                    )
                    result.items.append(
                        CrawlResultItem(
                            title=final_title,
                            source_url=detail.url or item.url,
                            doc_number=detail.doc_number or item.doc_number,
                            publish_date=detail.publish_date or item.publish_date,
                            status="skipped",
                            message="no benefit keyword",
                        )
                    )
                    continue

                policy = Policy(
                    policy_id=gen_policy_id(),
                    title=final_title,
                    doc_number=detail.doc_number or item.doc_number,
                    department=detail.department or item.department,
                    publish_date=detail.publish_date or item.publish_date,
                    level=source.level,
                    region_code=source.region_code,
                    region_name=source.region_name,
                    source_url=detail.url or item.url,
                    content_text=detail.content,
                    target_audience=source.target_audience,
                    status="active",
                    parse_status="pending_parse",
                )
                self.db.add(policy)
                await self.db.flush()

                result.new_written += 1
                result.items.append(
                    CrawlResultItem(
                        title=policy.title,
                        source_url=policy.source_url or "",
                        doc_number=policy.doc_number,
                        publish_date=policy.publish_date,
                        status="new",
                        policy_id=policy.policy_id,
                    )
                )
                written += 1

                # 限速
                await asyncio.sleep(settings.CRAWLER_REQUEST_DELAY)
            except Exception as e:
                logger.exception("源 %s 处理 '%s' 异常: %s", source.name, item.title, e)
                result.failed += 1
                result.items.append(
                    CrawlResultItem(
                        title=item.title,
                        source_url=item.url,
                        doc_number=item.doc_number,
                        publish_date=item.publish_date,
                        status="failed",
                        message=str(e)[:200],
                    )
                )

        logger.info(
            "源 %s 完成: total=%d new=%d dup=%d inv=%d nobenefit=%d fail=%d",
            source.name,
            result.total_fetched,
            result.new_written,
            result.skipped_duplicate,
            result.skipped_invalid,
            result.skipped_no_benefit,
            result.failed,
        )
        return result
