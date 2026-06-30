"""政策去重服务

三层去重：
- L1: doc_number 精确匹配
- L2: title + department + publish_date 三字段精确匹配
- L3: PG trigram 文本相似度去重（title > 0.6，±7 天窗口，仅 PG 可用）
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.policy import Policy
from app.services.crawler.base import PolicyListItem

logger = logging.getLogger(__name__)

# L3 相似度阈值和窗口（天数）
# 设计 4.4/11.5 写 0.9 是 tsvector 全文搜索语义；本实现用 pg_trgm similarity()
# （对中文更实际，无需 zhparser 扩展）。pg_trgm 下 0.9 几乎只有标题逐字相同才命中
# （≈关掉 L3），0.3 又偏松易误杀标题相近的不同政策；0.6 为折中阈值。
_TRGM_SIMILARITY_THRESHOLD = 0.6
_TRGM_DATE_WINDOW_DAYS = 7


class DedupService:
    """政策去重服务"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def is_duplicate(self, item: PolicyListItem) -> bool:
        """判断条目是否已存在

        返回 True 表示已存在（应跳过），False 表示新政策。
        """
        # L1: doc_number
        if item.doc_number:
            dup = await self._exists_by_doc_number(item.doc_number)
            if dup:
                logger.debug("L1 去重命中: doc_number=%s", item.doc_number)
                return True

        # L2: title + department + publish_date
        if await self._exists_by_triple(item):
            logger.debug("L2 去重命中: title=%s", item.title)
            return True

        # L3: trigram 文本相似度（仅 PG + pg_trgm 扩展可用时启用）
        if settings.is_postgres and item.title:
            if await self._exists_by_trgm_similar(item):
                logger.info("L3 去重命中: title='%s'（trigram 相似）", item.title)
                return True

        return False

    async def _exists_by_doc_number(self, doc_number: str) -> bool:
        stmt = select(Policy.policy_id).where(Policy.doc_number == doc_number).limit(1)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def _exists_by_triple(self, item: PolicyListItem) -> bool:
        stmt = select(Policy.policy_id).where(Policy.title == item.title)
        if item.department:
            stmt = stmt.where(Policy.department == item.department)
        if item.publish_date:
            stmt = stmt.where(Policy.publish_date == item.publish_date)
        stmt = stmt.limit(1)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def _exists_by_trgm_similar(self, item: PolicyListItem) -> bool:
        """L3: 使用 pg_trgm similarity() 在 ±7 天窗口内检测标题相似政策"""
        date_from = (item.publish_date or date.today()) - timedelta(days=_TRGM_DATE_WINDOW_DAYS)
        stmt = text(
            """
            SELECT policy_id FROM policies
            WHERE similarity(title, :title) > :threshold
              AND publish_date >= :date_from
            LIMIT 1
            """
        )
        result = await self.db.execute(
            stmt,
            {"title": item.title, "threshold": _TRGM_SIMILARITY_THRESHOLD, "date_from": date_from},
        )
        return result.scalar_one_or_none() is not None
