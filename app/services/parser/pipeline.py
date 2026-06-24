"""政策拆解 Pipeline

对应 progress.md 模块02。
核心流程：
1. 加载 parse_status='pending_parse' 政策（不重复处理已 parsed）
2. preprocess 文本
3. LLM 或 Mock 拆解（按 settings.use_mock_llm）
4. post_validator 校验清洗
5. 写回 parse_result / parse_status / parse_confidence / target_audience / policy_types
6. 复用 ProfileVectorizer.vectorize_policy 向量化入库
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.embedding_client import EmbeddingClient, get_embedding_client
from app.core.llm_client import LLMClient, get_llm_client
from app.core.vector_store import VectorStore, get_vector_store
from app.models.policy import Policy
from app.services.parser.llm_extractor import LLMExtractor
from app.services.parser.mock_extractor import MockPolicyExtractor
from app.services.parser.post_validator import validate
from app.services.parser.preprocessor import preprocess
from app.services.profile.profile_vectorizer import ProfileVectorizer

logger = logging.getLogger(__name__)


class ParsePipeline:
    """政策拆解 Pipeline"""

    def __init__(
        self,
        db: AsyncSession,
        llm_client: Optional[LLMClient] = None,
        embedding_client: Optional[EmbeddingClient] = None,
        vector_store: Optional[VectorStore] = None,
    ):
        self.db = db
        self.llm = llm_client or get_llm_client()
        self.embedding = embedding_client or get_embedding_client()
        self.store = vector_store or get_vector_store()
        self.vectorizer = ProfileVectorizer(self.embedding, self.store)
        self._llm_extractor: Optional[LLMExtractor] = None
        self._mock_extractor: Optional[MockPolicyExtractor] = None
        # LLM 拆解并发限流（与精细匹配 LLMFineMatcher 同款配置）：
        # Semaphore 限并发请求数，wait_for 超时降级。max(1,...) 防御 0/负值，=1 退化为串行。
        self._semaphore = asyncio.Semaphore(max(1, settings.LLM_BATCH_CONCURRENCY))

    @property
    def use_mock(self) -> bool:
        return settings.use_mock_llm

    @property
    def llm_extractor(self) -> LLMExtractor:
        if self._llm_extractor is None:
            self._llm_extractor = LLMExtractor(self.llm)
        return self._llm_extractor

    @property
    def mock_extractor(self) -> MockPolicyExtractor:
        if self._mock_extractor is None:
            self._mock_extractor = MockPolicyExtractor()
        return self._mock_extractor

    # ---- 对外 API ----
    async def list_pending(self, limit: int = 20) -> list[Policy]:
        """列出待拆解的政策"""
        stmt = (
            select(Policy)
            .where(Policy.parse_status == "pending_parse")
            .order_by(Policy.created_at.desc())
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def run(
        self,
        policy_id: Optional[str] = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """执行拆解

        两阶段：并发 LLM 拆解（瓶颈在外部 LLM 调用）→ 串行校验/写库/向量化。
        AsyncSession 不支持并发 flush，故 DB 写回必须串行。

        Args:
            policy_id: 单条处理（None=按 pending 批量）
            limit: 批量处理上限

        Returns:
            统计 dict（total/parsed/needs_review/failed + sample）
        """
        # 1. 加载候选
        if policy_id:
            pol = await self.db.get(Policy, policy_id)
            if not pol:
                return {
                    "total": 0,
                    "parsed": 0,
                    "needs_review": 0,
                    "failed": 0,
                    "used_backend": self.llm.backend_name,
                    "sample_policy_id": None,
                    "sample_target_audience": None,
                    "sample_policy_types": [],
                }
            pending: list[Policy] = [pol]
        else:
            pending = await self.list_pending(limit=limit)

        total = len(pending)
        if total == 0:
            return {
                "total": 0,
                "parsed": 0,
                "needs_review": 0,
                "failed": 0,
                "used_backend": "mock" if self.use_mock else self.llm.backend_name,
                "sample_policy_id": None,
                "sample_target_audience": None,
                "sample_policy_types": [],
            }

        # 2. 并发：LLM 拆解（仅并发外部 LLM 调用，不碰数据库）
        #    Semaphore 限流 + wait_for 超时降级，与精细匹配同款
        items = await self._extract_concurrent(pending)

        # 3. 串行：校验 + 写回 DB + flush + 向量化
        parsed = 0
        needs_review = 0
        failed = 0
        sample: Optional[Policy] = None
        for pol, text, raw, llm_conf, backend_tag in items:
            try:
                ok = await self._finalize_one(pol, text, raw, llm_conf, backend_tag)
                if ok is None:
                    failed += 1
                elif ok:
                    parsed += 1
                    if sample is None:
                        sample = pol
                else:
                    needs_review += 1
                    if sample is None:
                        sample = pol
            except Exception as e:
                logger.exception("拆解失败 policy_id=%s: %s", pol.policy_id, e)
                pol.parse_status = "failed"
                pol.parse_model = backend_tag
                failed += 1
            await self.db.flush()

        return {
            "total": total,
            "parsed": parsed,
            "needs_review": needs_review,
            "failed": failed,
            "used_backend": "mock" if self.use_mock else self.llm.backend_name,
            "sample_policy_id": sample.policy_id if sample else None,
            "sample_target_audience": sample.target_audience if sample else None,
            "sample_policy_types": sample.policy_types if sample else [],
        }

    # ---- 并发：LLM 拆解 ----
    async def _extract_concurrent(
        self, pending: list[Policy]
    ) -> list[tuple[Policy, Optional[str], Optional[dict[str, Any]], float, str]]:
        """并发执行 LLM 拆解（仅并发外部 LLM 调用，不碰数据库）

        与精细匹配（LLMFineMatcher）同款限流/超时机制：
        - Semaphore(LLM_BATCH_CONCURRENCY) 限并发请求数
        - wait_for(LLM_BATCH_TIMEOUT) 单条超时降级，超时/异常标记失败、不阻断批次

        Returns:
            list，顺序与 pending 严格对齐；每项
            (pol, text, raw, llm_conf, backend_tag)
            - text 为 None：正文为空或拆解超时/异常（→ 失败）
        """
        async def _one(pol: Policy):
            text = preprocess(pol.content_text or "")
            if not text:
                logger.warning("政策正文为空: %s", pol.policy_id)
                return pol, None, None, 0.0, (
                    "mock" if self.use_mock else self.llm.backend_name
                )

            audience_hint = pol.target_audience
            async with self._semaphore:
                try:
                    if self.use_mock:
                        raw, llm_conf = await asyncio.wait_for(
                            self.mock_extractor.extract(text, pol.title, audience_hint),
                            timeout=settings.LLM_BATCH_TIMEOUT,
                        )
                        backend_tag = "mock"
                    else:
                        raw, llm_conf = await asyncio.wait_for(
                            self.llm_extractor.extract(text, pol.title, audience_hint),
                            timeout=settings.LLM_BATCH_TIMEOUT,
                        )
                        backend_tag = self.llm.backend_name
                except asyncio.TimeoutError:
                    logger.warning(
                        "政策拆解超时(%ss) policy_id=%s，标记失败",
                        settings.LLM_BATCH_TIMEOUT,
                        pol.policy_id,
                    )
                    return pol, None, None, 0.0, (
                        "mock" if self.use_mock else self.llm.backend_name
                    )
                except Exception as e:
                    logger.warning("政策拆解异常 policy_id=%s: %s", pol.policy_id, e)
                    return pol, None, None, 0.0, (
                        "mock" if self.use_mock else self.llm.backend_name
                    )
            return pol, text, raw, llm_conf, backend_tag

        return await asyncio.gather(*[_one(pol) for pol in pending])

    # ---- 串行：校验 + 写回 + 向量化 ----
    async def _finalize_one(
        self,
        pol: Policy,
        text: Optional[str],
        raw: Optional[dict[str, Any]],
        llm_conf: float,
        backend_tag: str,
    ) -> Optional[bool]:
        """串行收尾：校验 + 写回 DB + 向量化（须在 DB 串行阶段调用）

        preprocess + extract 已在并发段完成。

        Returns:
            True=parsed；False=needs_review；None=failed
        """
        # 正文为空或拆解超时/异常
        if not text or raw is None:
            pol.parse_status = "failed"
            pol.parse_model = backend_tag
            return None

        audience_hint = pol.target_audience

        # 强制清洗校验
        clean, conf, needs_review = validate(
            raw, raw.get("target_audience") or audience_hint
        )

        # 合并 LLM 自评与后校验兜底
        if not raw.get("confidence"):
            conf = max(conf, llm_conf)

        pol.parse_result = clean
        pol.parse_confidence = conf
        pol.parse_status = "needs_review" if needs_review else "parsed"
        pol.parsed_at = datetime.utcnow()
        pol.parse_model = backend_tag
        pol.target_audience = clean["target_audience"]
        pol.policy_types = clean.get("policy_type") or []

        # 复用现有向量化
        try:
            await self.vectorizer.vectorize_policy(pol, pol.policy_id)
        except Exception as e:
            logger.warning("政策向量化失败 policy_id=%s: %s", pol.policy_id, e)

        return (not needs_review)
