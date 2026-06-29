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

import asyncio
import logging
from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.embedding_client import EmbeddingClient, get_embedding_client
from app.core.llm_client import LLMClient, get_llm_client
from app.core.vector_store import VectorStore, get_vector_store
from app.models.enterprise import Enterprise
from app.models.individual import Individual
from app.models.match_result import MatchResult
from app.models.policy import Policy
from app.models.user import User
from app.services.matcher import enterprise_rule_filter, individual_rule_filter, ranker
from app.services.matcher.llm_fine_matcher import LLMFineMatcher
from app.services.matcher.vector_recall import VectorRecall
from app.services.profile.profile_vectorizer import ProfileVectorizer
from app.core.exceptions import NotFoundError
from app.utils.id_gen import gen_match_id

logger = logging.getLogger(__name__)


async def _emit_progress(on_progress: Any, payload: dict[str, Any]) -> None:
    """安全发射一个「阶段进度」事件给可选的 on_progress 回调。

    on_progress 为 None（定时任务 / recalc 等不传）时直接 return；回调自身异常
    吞掉记 debug（不阻塞匹配主流程）。风格对齐 ``llm_fine_matcher`` 的 on_batch
    异常处理。
    """
    if on_progress is None:
        return
    try:
        await on_progress(payload)
    except Exception:
        logger.debug("on_progress 回调异常，已忽略", exc_info=True)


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
        on_progress: Any = None,
    ) -> dict[str, Any]:
        """实时匹配（用户传入画像信息，不强制保存）

        对应文档 11.3 match_realtime。

        Args:
            on_batch: 透传给精细匹配器，每批 LLM 结果完成时回调（携带进度 meta）。
            on_progress: 可选异步回调，匹配各阶段发射「阶段事件」
                （``{"type":"stage", "stage":..., "label":..., ...计数}``），供 SSE
                前端展示「在干嘛、进度到哪」。默认 None（定时任务 / recalc 不传）。
        """
        logger.info("开始实时匹配: user_type=%s, top_k=%d", user_type, top_k)
        await _emit_progress(on_progress, {"stage": "loading", "label": "正在加载政策库…"})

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
        await _emit_progress(
            on_progress,
            {
                "stage": "filtering",
                "label": f"硬规则筛选完成：{len(all_policies)} → {len(filtered)} 条",
            },
        )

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
        await _emit_progress(
            on_progress,
            {"stage": "recalling", "label": "向量召回完成，正在取交集…"},
        )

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
        await _emit_progress(
            on_progress,
            {
                "stage": "matching",
                "label": f"开始 LLM 精细匹配（{len(candidates)} 条候选）…",
                "candidates": len(candidates),
            },
        )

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
        await _emit_progress(
            on_progress, {"stage": "ranking", "label": "正在排序与生成建议…"}
        )
        ranked = ranker.rank(llm_results)[:top_k]

        # 7.5 同标题去重（原文优先，去掉「政策解读」等重复版）
        ranked = self._dedup_similar_policies(ranked)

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

    async def persist_results(
        self,
        db: AsyncSession,
        user_id: str,
        user_type: str,
        entity_id: Optional[str],
        items: list[dict[str, Any]],
    ) -> int:
        """把一批匹配结果落库（删旧插新，库只留该 user_id 最新一批）。

        只 ``flush`` 不 ``commit``——事务边界交调用方（``daily_full_match`` 每用户
        独立提交、``_run_match`` 随会话退出提交）。这样「删除 + 插入」作为一个
        整体对并发查询可见：PG MVCC 下其他事务读到的是旧批次或新批次，不会读到
        中间空状态。

        已知代价：删旧插新会丢失旧记录的 ``notified`` / ``notified_at``（已通知
        状态重置为未通知）。当前无主动匹配推送，无重复通知风险；未来若需保留应
        改为按 ``(user_id, policy_id)`` upsert（属增量刷新范畴）。

        ``policy_title`` / ``department`` / ``region_name`` / ``publish_year`` /
        ``level`` 不落库——查询时 JOIN policies 表取，避免冗余列与政策标题变更的
        一致性问题。

        Args:
            db: 异步会话（可与 ``match_realtime`` 同会话）。
            user_id: 用户 ID（匿名匹配不调本方法）。
            user_type: enterprise / individual。
            entity_id: enterprise_id / individual_id（可空，仅记录用）。
            items: ``match_realtime`` 返回的 items 列表。

        Returns:
            实际写入条数。
        """
        # item 中与 MatchResult 列直接对应的 9 个字段
        direct_fields = (
            "policy_id",
            "match_score",
            "match_level",
            "recommendation",
            "condition_analysis",
            "support_summary",
            "risk_notes",
            "application_deadline",
            "days_remaining",
        )

        # 1. 删旧（该 user_id 全部；空 items 也删，保证「最新批次」语义）
        await db.execute(delete(MatchResult).where(MatchResult.user_id == user_id))

        # 2. 插新
        now = datetime.utcnow()
        new_rows = []
        for item in items:
            row = MatchResult(
                match_id=gen_match_id(),
                user_id=user_id,
                user_type=user_type,
                entity_id=entity_id,
                notified=False,
                notified_at=None,
                created_at=now,
                updated_at=now,
            )
            for field in direct_fields:
                setattr(row, field, item.get(field))
            new_rows.append(row)
        db.add_all(new_rows)

        await db.flush()
        return len(new_rows)

    # ---- 内部方法 ----
    async def _load_active_policies(
        self, target_audience: Optional[str] = None
    ) -> list[Policy]:
        """加载可匹配的 active 政策（已拆解 + 有实质支持）。

        过滤两类「不该进匹配」的政策：
        1. ``pending_parse`` 等未拆解的：条件全空，规则过滤会按懒填写误放行，
           LLM 又凭标题瞎打高分（如警示公告排第一）。
        2. 拆解后确认无实质支持的（``policy_types`` 与 ``support_content.type``
           均空）：纯公告/通知，对企业或个人无实际帮助。

        懒填写原则管「用户画像缺字段放行」，这里管「政策本身没料」——两者不同。
        """
        stmt = select(Policy).where(Policy.status == "active")
        if target_audience:
            stmt = stmt.where(Policy.target_audience == target_audience)
        result = await self.db.execute(stmt)
        policies = list(result.scalars().all())
        return [p for p in policies if _is_actionable_policy(p)]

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

    @staticmethod
    def _generate_suggestions(
        profile: dict[str, Any],
        user_type: str,
        results: list[dict[str, Any]],
    ) -> list[str]:
        """根据匹配结果生成画像完善建议（纯函数，不依赖实例状态）"""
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
        # 同时数「条件数」与「涉及的政梂数」，文案避免「条」字歧义（原"5条"实为5个条件）
        condition_gap_count = 0
        policy_gap_count = 0
        for r in results:
            gap_in_policy = False
            for c in r.get("condition_analysis", []):
                if c.get("is_info_gap"):
                    condition_gap_count += 1
                    gap_in_policy = True
            if gap_in_policy:
                policy_gap_count += 1

        if condition_gap_count > 0:
            suggestions.append(
                f"有 {condition_gap_count} 个匹配条件因画像信息缺失无法判定"
                f"（涉及 {policy_gap_count} 条政策），完善画像可获得更精准结果"
            )

        return suggestions[:5]

    @staticmethod
    def _dedup_similar_policies(
        ranked: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """同源政策去重：核心标题高度相似只留一条（原文优先、去掉「政策解读」类重复）。

        「解读」类判定：标题含 政策解读 / 解读 / 答记者问 / 图解 / 一图读懂。
        normalize：去书名号、引号、标点、空白，再反复剥掉结尾解读类后缀。
        相似判定：normalize 后公共前缀占较短者 ≥ 0.85 即视为同源（容忍同一文件
        不同发布物的细微差异，如「…政策措施的通知」vs「…政策的通知政策解读」）；
        较短者不足 6 字不判，避免短串误命中。同组多条时优先留原文（非解读），
        同为原文/解读则留分数高者。
        """
        interp_keywords = ("政策解读", "解读", "答记者问", "图解", "一图读懂")
        # 书名号 / 引号 / 常见标点 / 空白：剥掉后再比，避免「《x》政策解读」类干扰
        strip_chars = "《》“”‘’\"'，。、；：！？（）()【】[]「」—_-· \t　"

        def normalize(title: str) -> str:
            t = (title or "").strip()
            for ch in strip_chars:
                t = t.replace(ch, "")
            # 反复剥结尾解读类后缀（如「xxx政策解读」→「xxx」）
            changed = True
            while changed:
                changed = False
                for kw in interp_keywords:
                    if t.endswith(kw):
                        t = t[: -len(kw)]
                        changed = True
            return t

        def is_interp(title: str) -> bool:
            return any(kw in (title or "") for kw in interp_keywords)

        def core_similar(a: str, b: str) -> bool:
            na, nb = normalize(a), normalize(b)
            if not na or not nb:
                return False
            if na == nb:
                return True
            shorter, longer = (na, nb) if len(na) <= len(nb) else (nb, na)
            if len(shorter) < 6:
                return False  # 太短，前缀比例/子串都不可靠，宁可不并
            # 1) 前缀高度重合：同一文件不同文种（如「政策措施的通知」vs「政策的通知」）
            common = 0
            for ca, cb in zip(na, nb):
                if ca == cb:
                    common += 1
                else:
                    break
            if common / len(shorter) >= 0.85:
                return True
            # 2) 子串包含：解读版短标题（如「XX实施办法」）含于原文版长标题
            #    （「…关于印发XX实施办法的通知」），门槛 ≥8 字防短串误命中
            if len(shorter) >= 8 and shorter in longer:
                return True
            return False

        # 贪心分组：与组内任一成员核心相似即并入（避免相似度无传递性的漏并）
        groups: list[list[int]] = []  # 每个元素为同组下标列表
        for idx, r in enumerate(ranked):
            title = r.get("policy_title", "")
            placed = False
            for g in groups:
                if any(
                    core_similar(title, ranked[m].get("policy_title", "")) for m in g
                ):
                    g.append(idx)
                    placed = True
                    break
            if not placed:
                groups.append([idx])

        # 每组择优：原文（非解读）优先；同为原文/解读则分数高者优先
        keep: set[int] = set()
        for g in groups:
            if len(g) == 1:
                keep.add(g[0])
                continue
            originals = [i for i in g if not is_interp(ranked[i].get("policy_title", ""))]
            pool = originals if originals else g
            keep.add(max(pool, key=lambda i: ranked[i].get("match_score", 0)))

        return [r for i, r in enumerate(ranked) if i in keep]


def _is_actionable_policy(policy: Policy) -> bool:
    """政策是否「可匹配」：已拆解 且 有实质支持。

    复用拆解阶段已有字段（``parse_status`` / ``policy_types`` 列 /
    ``parse_result.support_content.type``），不碰 JSONB 查询、跨库无差异：
    - 必须 ``parse_status == "parsed"``：未拆解的政策条件全空，规则过滤会误放行。
    - 且 ``policy_types`` 非空 或 ``support_content.type`` 非空：确认对企业/个人有
      实质支持，挡掉纯公告/警示类（如「关于警惕…诈骗的声明」）。
    """
    if policy.parse_status != "parsed":
        return False
    has_type = bool(policy.policy_types)
    pr = policy.parse_result
    support = pr.get("support_content") if isinstance(pr, dict) else None
    has_support = bool(isinstance(support, dict) and support.get("type"))
    return has_type or has_support


def _calc_days_remaining(deadline: Optional[date]) -> Optional[int]:
    """计算距截止日期的天数"""
    if not deadline:
        return None
    today = date.today()
    delta = (deadline - today).days
    return max(0, delta) if delta >= 0 else 0


# 进程内「重算中」用户集合，用于 trigger_recalc 去重（单 worker 有效；
# 多 worker 横向扩展需换 Redis SET NX）。与 matches.py 的 ``_running_tasks``
# 进程内任务表同款约定。
_RECALCING_USERS: set[str] = set()


async def recalc_user(user_id: str) -> dict[str, Any]:
    """后台重算单用户并落库（删旧插新，库只留该用户最新一批）。

    开独立 session + 独立事务，异常自捕获不外抛——既供 ``daily_full_match``
    （批量遍历）也供画像变更触发（单发，``trigger_recalc``）复用，保证「该用户
    最新一批匹配结果」始终与当前画像一致。

    Args:
        user_id: 用户 ID。

    Returns:
        ``{user_id, matched, error}``——``matched`` 为落库条数，``error`` 为
        ``None`` 或错误描述（出错时不抛，由调用方按 ``error`` 统计/记录）。
    """
    # 函数内 import：保持测试可 monkeypatch async_session_factory（与 daily 同款）
    from app.core.database import async_session_factory
    from app.models.user import User

    try:
        async with async_session_factory() as db:
            user = await db.get(User, user_id)
            if user is None:
                return {"user_id": user_id, "matched": 0, "error": "user_not_found"}

            pipeline = MatchPipeline(db=db)
            result = await pipeline.match_by_user_id(user_id=user_id)

            # 取 entity_id（enterprise_id / individual_id），仅记录用
            entity_id: Optional[str] = None
            if user.user_type == "enterprise":
                ent = await pipeline._get_enterprise(user_id)
                entity_id = ent.enterprise_id if ent else None
            elif user.user_type == "individual":
                ind = await pipeline._get_individual(user_id)
                entity_id = ind.individual_id if ind else None

            written = await pipeline.persist_results(
                db=db,
                user_id=user_id,
                user_type=user.user_type,
                entity_id=entity_id,
                items=result.get("items", []),
            )
            await db.commit()

        logger.info("重算单用户完成 %s: %d 条已落库", user_id, written)
        return {"user_id": user_id, "matched": written, "error": None}
    except Exception as e:
        # async with 退出时已自动 rollback，该用户保留上一批结果
        logger.exception("重算单用户失败 %s", user_id)
        return {
            "user_id": user_id,
            "matched": 0,
            "error": f"{type(e).__name__}: {e}",
        }


def trigger_recalc(user_id: str) -> None:
    """触发单用户后台重算（画像变更后调用，不阻塞调用方）。

    去重：若该用户已有重算在跑（``_RECALCING_USERS``），本次跳过——短时间连续
    改画像（如 Agent 对话多次更新）不会叠加重算，靠下一次变更或 daily 4AM 兜底
    补齐最终一致性。任务用 ``asyncio.create_task`` 起在独立 event loop，不绑定
    调用方请求生命周期（请求结束/断开不影响，与 matches.py ``_run_match`` 同款）。
    """
    if user_id in _RECALCING_USERS:
        logger.info("用户 %s 重算已在进行，跳过本次触发", user_id)
        return

    _RECALCING_USERS.add(user_id)

    async def _wrapper() -> None:
        try:
            await recalc_user(user_id)
        finally:
            _RECALCING_USERS.discard(user_id)

    asyncio.create_task(_wrapper(), name=f"recalc:{user_id}")
