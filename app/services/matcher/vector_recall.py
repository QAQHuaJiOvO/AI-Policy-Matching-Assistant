"""向量召回服务

调用 VectorStore.search 从政策向量库中召回 top_k 相关政策。
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from app.core.vector_store import VectorStore
from app.services.profile.profile_vectorizer import COLLECTION_POLICY

logger = logging.getLogger(__name__)


class VectorRecall:
    """向量召回器"""

    def __init__(self, vector_store: VectorStore):
        self.store = vector_store

    async def recall(
        self,
        query_vector: list[float],
        top_k: int = 50,
        target_audience: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """向量召回

        Args:
            query_vector: 用户画像向量
            top_k: 召回数量
            target_audience: 过滤 target_audience (enterprise/individual)

        Returns:
            [{"id", "score", "metadata": {"policy_id", ...}}, ...]
        """
        filter_expr = None
        if target_audience:
            filter_expr = {"target_audience": target_audience}

        results = await self.store.search(
            collection=COLLECTION_POLICY,
            query_vector=query_vector,
            top_k=top_k,
            filter_expr=filter_expr,
        )

        logger.info("向量召回完成: %d 条结果 (top_k=%d)", len(results), top_k)
        return results

    async def recall_by_policy_ids(
        self,
        query_vector: list[float],
        candidate_ids: list[str],
        top_k: int = 50,
    ) -> list[dict[str, Any]]:
        """在指定候选政策 ID 范围内做向量召回

        用于规则过滤后，缩小向量召回范围。
        """
        # 先拿所有候选
        all_results = await self.store.search(
            collection=COLLECTION_POLICY,
            query_vector=query_vector,
            top_k=len(candidate_ids) + 10,  # 多取一些以防过滤后不够
            filter_expr=None,
        )

        # 过滤到候选集
        id_set = set(candidate_ids)
        filtered = []
        for r in all_results:
            pol_id = r.get("metadata", {}).get("policy_id")
            if pol_id and pol_id in id_set:
                filtered.append(r)

        return filtered[:top_k]
