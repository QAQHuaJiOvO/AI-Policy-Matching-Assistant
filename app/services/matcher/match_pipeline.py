"""统一匹配引擎 Pipeline

对应文档 7.1 + 11.3。
核心编排：
1. 加载所有 active 政策
2. 硬规则过滤（按 user_type 选 filter）
3. 向量召回 top_k=50
4. 取规则过滤 ∩ 向量召回 的交集
5. LLM 精细匹配
6. 排序
7. 附加 suggestions
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.embedding_client import EmbeddingClient, get_embedding_client
from app.core.llm_client import LLMClient, get_llm_client
from app.core.vector_store import VectorStore, get_vector_store
from app.models.enterprise import Enterprise
from app.models.individual import Individual
from app.models.policy import Policy
from app.models.user import User
from app.services.matcher import enterprise_rule_filter, individual_rule_filter, ranker
from app.services.matcher.llm_fine_matcher import LLMFineMatcher
from app.services.matcher.vector_recall import VectorRecall
from app.services.profile.profile_vectorizer import ProfileVectorizer
from app.core.exceptions import NotFoundError

logger = logging.getLogger(__name__)


class MatchPipeline:
    """统一匹配引擎"""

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
        self.recall = VectorRecall(self.store)
        self.fine_matcher = LLMFineMatcher(self.llm)

    async def match_realtime(
        self,
        user_type: str,
        profile: dict[str, Any],
        top_k: int = 20,
        user_id: Optional[str] = None,
        on_batch: Any = None,
    ) -> dict[str, Any]:
        """实时匹配（用户传入画像信息，不强制保存）

        对应文档 11.3 match_realtime。
        """
        logger.info("开始实时匹配: user_type=%s, top_k=%d", user_type, top_k)

        # 1. 加载所有 active 政策
        all_policies = await self._load_active_policies(target_audience=user_type)
        if not all_policies:
            logger.warning("无可用政策")
            return self._empty_response(user_type)

        # 2. 硬规则过滤
        if user_type == "enterprise":
            filtered = [
                p for p in all_policies
                if enterprise_rule_filter.enterprise_rule_filter(profile, p)
            ]
        else:
            filtered = [
                p for p in all_policies
                if individual_rule_filter.individual_rule_filter(profile, p)
            ]
        logger.info("硬规则过滤: %d -> %d 条", len(all_policies), len(filtered))

        if not filtered:
            # 过滤后为空，直接返回（懒填写场景仍可能有结果）
            return self._empty_response(user_type)

        # 3. 向量召回
        try:
            summary, _ = await self.vectorizer.vectorize_profile_dict(
                user_type, profile, entity_id=user_id or "temp"
            )
            profile_vector = await self.embedding.embed(summary)
            recalled = await self.recall.recall(
                query_vector=profile_vector,
                top_k=50,
                target_audience=user_type,
            )
        except Exception as e:
            logger.warning("向量召回失败，跳过: %s", e)
            recalled = []

        # 4. 取交集（规则过滤 ∩ 向量召回）
        recalled_policy_ids = {
            r.get("metadata", {}).get("policy_id") for r in recalled
        }
        recalled_policy_ids.discard(None)

        if recalled_policy_ids:
            # 有向量结果 -> 取交集
            candidates = [
                p for p in filtered if p.policy_id in recalled_policy_ids
            ]
            # 如果交集太小，放宽到规则过滤结果
            if len(candidates) < 3:
                logger.info("交集过小(%d)，使用规则过滤全量", len(candidates))
                candidates = filtered
        else:
            # 无向量结果 -> 用规则过滤结果
            candidates = filtered

        logger.info("最终候选: %d 条政策", len(candidates))

        # 5. LLM 精细匹配
        policies_data = [
            {
                "policy_id": p.policy_id,
                "title": p.title,
                "parse_result": p.parse_result,
                "expiry_date": p.expiry_date,
                "department": p.department,
            }
            for p in candidates
        ]

        llm_results = await self.fine_matcher.match_batch(
            profile, policies_data, user_type, on_batch=on_batch
        )

        # 6. 补充申报截止信息 + 卡片展示元数据（受理部门/年度/地区/级别）
        pol_map = {p.policy_id: p for p in candidates}
        for r in llm_results:
            pol = pol_map.get(r.get("policy_id"))
            if pol:
                r["application_deadline"] = pol.expiry_date
                r["days_remaining"] = _calc_days_remaining(pol.expiry_date)
                r["department"] = pol.department or ""
                r["region_name"] = pol.region_name or ""
                r["publish_year"] = pol.publish_date.year if pol.publish_date else None
                r["level"] = pol.level or ""

        # 7. 排序
        ranked = ranker.rank(llm_results)[:top_k]

        # 8. 生成建议
        suggestions = self._generate_suggestions(profile, user_type, ranked)

        return {
            "total": len(ranked),
            "items": ranked,
            "suggestions": suggestions,
            "used_llm_backend": self.llm.backend_name,
            "used_embedding_backend": self.embedding.backend_name,
        }

    async def match_by_user_id(
        self,
        user_id: str,
        top_k: int = 20,
    ) -> dict[str, Any]:
        """按用户 ID 匹配（加载已保存画像）"""
        user = await self.db.get(User, user_id)
        if not user:
            raise NotFoundError("User", user_id)

        if user.user_type == "enterprise":
            ent = await self._get_enterprise(user_id)
            if not ent:
                raise NotFoundError("Enterprise", f"user={user_id}")
            profile = self._enterprise_to_dict(ent)
        else:
            ind = await self._get_individual(user_id)
            if not ind:
                raise NotFoundError("Individual", f"user={user_id}")
            profile = self._individual_to_dict(ind)

        return await self.match_realtime(
            user_type=user.user_type,
            profile=profile,
            top_k=top_k,
            user_id=user_id,
        )

    # ---- 内部方法 ----
    async def _load_active_policies(
        self, target_audience: Optional[str] = None
    ) -> list[Policy]:
        """加载 active 状态的政策"""
        stmt = select(Policy).where(Policy.status == "active")
        if target_audience:
            stmt = stmt.where(Policy.target_audience == target_audience)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def _get_enterprise(self, user_id: str) -> Optional[Enterprise]:
        stmt = select(Enterprise).where(Enterprise.user_id == user_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def _get_individual(self, user_id: str) -> Optional[Individual]:
        stmt = select(Individual).where(Individual.user_id == user_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    def _enterprise_to_dict(self, ent: Enterprise) -> dict[str, Any]:
        """ORM 转 dict"""
        return {
            "name": ent.name,
            "credit_code": ent.credit_code,
            "legal_rep": ent.legal_rep,
            "reg_capital": ent.reg_capital,
            "establish_date": ent.establish_date,
            "operating_years": ent.operating_years,
            "reg_address": ent.reg_address,
            "industry_code": ent.industry_code,
            "industry_name": ent.industry_name,
            "industry_tags": ent.industry_tags,
            "revenue_estimate": ent.revenue_estimate,
            "employee_count": ent.employee_count,
            "scale_level": ent.scale_level,
            "is_above_designated": ent.is_above_designated,
            "qualifications": ent.qualifications,
            "invention_patents": ent.invention_patents,
            "rd_ratio": ent.rd_ratio,
            "business_scope_detail": ent.business_scope_detail,
        }

    def _individual_to_dict(self, ind: Individual) -> dict[str, Any]:
        return {
            "name": ind.name,
            "gender": ind.gender,
            "age": ind.age,
            "hukou_region_code": ind.hukou_region_code,
            "current_region_code": ind.current_region_code,
            "current_region_name": ind.current_region_name,
            "education": ind.education,
            "graduation_year": ind.graduation_year,
            "major": ind.major,
            "employment_status": ind.employment_status,
            "employer_name": ind.employer_name,
            "employer_type": ind.employer_type,
            "occupation": ind.occupation,
            "monthly_income": ind.monthly_income,
            "annual_income": ind.annual_income,
            "social_security_years": ind.social_security_years,
            "marital_status": ind.marital_status,
            "has_children": ind.has_children,
            "housing_type": ind.housing_type,
            "has_house_in_city": ind.has_house_in_city,
            "special_identities": ind.special_identities,
        }

    def _empty_response(self, user_type: str) -> dict[str, Any]:
        return {
            "total": 0,
            "items": [],
            "suggestions": [],
            "used_llm_backend": self.llm.backend_name,
            "used_embedding_backend": self.embedding.backend_name,
        }

    def _generate_suggestions(
        self,
        profile: dict[str, Any],
        user_type: str,
        results: list[dict[str, Any]],
    ) -> list[str]:
        """根据匹配结果生成画像完善建议"""
        suggestions = []

        if user_type == "enterprise":
            if not profile.get("qualifications"):
                suggestions.append("填写企业资质（如高新技术企业）可匹配更多政策")
            if not profile.get("revenue_estimate"):
                suggestions.append("补充营收区间可提升资金类政策匹配精度")
            if not profile.get("rd_ratio"):
                suggestions.append("填写研发投入占比有助于匹配研发相关优惠")
        else:
            if not profile.get("education"):
                suggestions.append("填写学历信息可匹配人才/教育类政策")
            if not profile.get("employment_status"):
                suggestions.append("填写就业状态可匹配就业扶持政策")
            if not profile.get("social_security_years"):
                suggestions.append("填写社保年限可提升补贴类政策匹配精度")
            if not profile.get("special_identities"):
                suggestions.append("如有特殊身份（退役军人等）请填写，可匹配专项政策")

        # 检查匹配结果中的信息不足标记
        info_gap_count = 0
        for r in results:
            for c in r.get("condition_analysis", []):
                exp = c.get("explanation", "")
                if "信息不足" in exp or "未填写" in exp:
                    info_gap_count += 1

        if info_gap_count > 0:
            suggestions.append(
                f"有 {info_gap_count} 条匹配条件信息不足，完善画像可获得更精准结果"
            )

        return suggestions[:5]


def _calc_days_remaining(deadline: Optional[date]) -> Optional[int]:
    """计算距截止日期的天数"""
    if not deadline:
        return None
    today = date.today()
    delta = (deadline - today).days
    return max(0, delta) if delta >= 0 else 0
