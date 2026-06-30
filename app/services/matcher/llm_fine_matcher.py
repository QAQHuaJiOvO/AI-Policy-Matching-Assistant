"""LLM 精细匹配器

对应文档 7.1 Step3 / 11.3。
每次发 LLM_BATCH_SIZE（默认 2）个政策给 LLM，控制 token，失败重试 1 次，降级 MockLLM。
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from app.config import settings
from app.core.llm_client import LLMClient, MockLLMClient
from app.core.exceptions import LLMError

logger = logging.getLogger(__name__)

# Prompt 模板路径
PROMPT_DIR = Path(__file__).parent.parent.parent.parent / "configs" / "prompts"
ENTERPRISE_PROMPT_FILE = PROMPT_DIR / "llm_fine_match_enterprise.txt"
INDIVIDUAL_PROMPT_FILE = PROMPT_DIR / "llm_fine_match_individual.txt"

# 每批次最多处理的政策数（越小单批越快，第一批结果越早出；经 LLM_BATCH_SIZE 配置）
BATCH_SIZE = settings.LLM_BATCH_SIZE


class LLMFineMatcher:
    """LLM 精细匹配"""

    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client
        self._enterprise_prompt = self._load_prompt(ENTERPRISE_PROMPT_FILE)
        self._individual_prompt = self._load_prompt(INDIVIDUAL_PROMPT_FILE)
        # 批次并发限流（Python 3.12 下 Semaphore 可在 __init__ 安全创建；
        # max(1, ...) 防御 0/负值；=1 时退化为串行，等价原实现）
        self._semaphore = asyncio.Semaphore(max(1, settings.LLM_BATCH_CONCURRENCY))

    def _load_prompt(self, path: Path) -> str:
        """加载 prompt 模板"""
        try:
            return path.read_text(encoding="utf-8")
        except FileNotFoundError:
            logger.warning("Prompt 模板未找到: %s，使用默认模板", path)
            return "请根据企业/个人画像评估候选政策匹配度，输出 JSON。"

    async def match_batch(
        self,
        profile: dict[str, Any],
        policies: list[dict[str, Any]],
        user_type: str,
        on_batch: Any = None,
    ) -> list[dict[str, Any]]:
        """批量精细匹配（并发执行各批次，可逐批回调）

        每次 BATCH_SIZE 个政策发给 LLM，控制 token。多批并发（as_completed
        保留并发收益），单批超时/失败自动降级 MockLLM。

        Args:
            on_batch: 可选异步回调，每批结果完成后调用
                ``await on_batch(results, meta)``，meta 携带候选总数 / 累计已匹配 /
                总批数 / 已完成批数，供 SSE ``progress`` 事件前端展示「已精细匹配
                N/M 条」+ 进度条（流式「边算边看」）。None 时等价原实现（全部完成后返回）。

        Returns:
            匹配结果列表（按完成顺序累积；最终排序由 pipeline 负责）
        """
        if not policies:
            return []

        batches = [
            policies[i : i + BATCH_SIZE]
            for i in range(0, len(policies), BATCH_SIZE)
        ]
        coros = [
            self._match_batch_with_fallback(profile, batch, user_type)
            for batch in batches
        ]

        # meta 进度计数：候选总数 = 本批匹配收到的 policies 长度（pipeline 把候选全量
        # 传入）；总批数 = 向上取整划分；逐批完成时累计 matched。
        total_candidates = len(policies)
        total_batches = len(batches)
        batch_done = 0
        all_results: list[dict[str, Any]] = []
        # as_completed：所有批次并发跑，按完成顺序逐个处理（保留并发）。
        # 相比 gather，可在每批完成时即时回调，支撑「边算边看」。
        for coro in asyncio.as_completed(coros):
            results = await coro
            all_results.extend(results)
            batch_done += 1
            if on_batch is not None:
                meta = {
                    "total_candidates": total_candidates,
                    "matched": len(all_results),  # 累计已匹配
                    "total_batches": total_batches,
                    "batch_done": batch_done,
                }
                try:
                    await on_batch(results, meta)
                except Exception:
                    logger.warning("on_batch 回调异常，已忽略", exc_info=True)

        return all_results

    async def _match_batch_with_fallback(
        self,
        profile: dict[str, Any],
        policies: list[dict[str, Any]],
        user_type: str,
    ) -> list[dict[str, Any]]:
        """单批匹配 + 超时/失败降级 Mock（并发执行单元）

        含 Semaphore 限流，避免打满 LLM 后端的并发配额。
        """
        async with self._semaphore:
            try:
                return await self._match_single_batch(
                    profile, policies, user_type, retry=0
                )
            except (LLMError, Exception) as e:
                logger.warning("LLM 批次匹配失败，降级 MockLLM: %s", e)
                mock = MockLLMClient()
                context = json.dumps(
                    {"profile": profile, "policies": policies},
                    ensure_ascii=False,
                    default=str,
                )
                mock_result = await mock.chat_completion_json(
                    messages=[{"role": "user", "content": context}]
                )
                return mock_result.get("results", [])

    async def _match_single_batch(
        self,
        profile: dict[str, Any],
        policies: list[dict[str, Any]],
        user_type: str,
        retry: int = 0,
    ) -> list[dict[str, Any]]:
        """单批次匹配（含重试 + 单批超时）"""
        try:
            messages = self._build_match_prompt(profile, policies, user_type)
            result = await asyncio.wait_for(
                self.llm.chat_completion_json(
                    messages=messages,
                    temperature=0.0,  # 匹配/判定属确定性场景，温度置 0 减少抖动
                    max_tokens=4096,
                ),
                timeout=settings.LLM_BATCH_TIMEOUT,
            )
            return self._parse_response(result, policies)
        except asyncio.TimeoutError as e:
            # 单批超时：转 LLMError，由 _match_batch_with_fallback 降级 Mock
            raise LLMError(
                f"单批 LLM 调用超时({settings.LLM_BATCH_TIMEOUT}s)"
            ) from e
        except Exception as e:
            if retry < 1:
                logger.warning("LLM 调用失败，重试 1 次: %s", e)
                return await self._match_single_batch(
                    profile, policies, user_type, retry=retry + 1
                )
            raise

    def _build_match_prompt(
        self,
        profile: dict[str, Any],
        policies: list[dict[str, Any]],
        user_type: str,
    ) -> list[dict[str, str]]:
        """构建匹配 prompt"""
        template = (
            self._enterprise_prompt if user_type == "enterprise" else self._individual_prompt
        )

        # 序列化 profile（去除敏感/冗余字段）
        profile_clean = self._clean_profile(profile, user_type)
        profile_json = json.dumps(profile_clean, ensure_ascii=False, indent=2, default=str)

        # 序列化 policies（只保留必要字段）
        policies_clean = []
        for p in policies:
            policies_clean.append(
                {
                    "policy_id": _get(p, "policy_id"),
                    "title": _get(p, "title"),
                    "parse_result": _get(p, "parse_result") or {},
                }
            )
        policies_json = json.dumps(policies_clean, ensure_ascii=False, indent=2, default=str)

        prompt = template.replace("{profile_json}", profile_json).replace(
            "{policies_json}", policies_json
        )

        return [
            {"role": "system", "content": "你是专业的政策匹配分析师。"},
            {"role": "user", "content": prompt},
        ]

    def _clean_profile(self, profile: dict[str, Any], user_type: str) -> dict[str, Any]:
        """清洗画像数据，去除敏感/冗余字段"""
        # 移除的字段
        skip_keys = {"id_card_hash", "vector_id", "summary_text", "created_at", "updated_at"}
        return {k: v for k, v in profile.items() if k not in skip_keys and v is not None}

    def _parse_response(
        self,
        response: dict[str, Any],
        policies: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """解析 LLM 响应，容错处理"""
        results = response.get("results", [])
        if not isinstance(results, list):
            results = []

        # 构建政策 ID -> title 映射（兜底用）
        pol_title_map = {
            _get(p, "policy_id"): _get(p, "title", "") for p in policies
        }

        parsed_results = []
        for item in results:
            if not isinstance(item, dict):
                continue

            policy_id = item.get("policy_id", "")

            # 容错：补全缺失字段
            score = item.get("match_score", 50)
            if not isinstance(score, (int, float)):
                score = 50
            score = max(0, min(100, int(score)))

            level = item.get("match_level") or self._score_to_level(score)
            rec = item.get("recommendation") or self._score_to_recommendation(score)

            conditions = item.get("condition_analysis", [])
            if not isinstance(conditions, list):
                conditions = []

            # 确保每条 condition 完整
            # is_info_gap：信息不足/未填写，供前端标记与建议计数复用（判定逻辑统一在此）
            valid_conditions = []
            for c in conditions:
                if isinstance(c, dict):
                    exp = c.get("explanation", "")
                    valid_conditions.append(
                        {
                            "condition": c.get("condition", ""),
                            "policy_requirement": c.get("policy_requirement", ""),
                            "entity_status": c.get("entity_status", ""),
                            "met": bool(c.get("met", False)),
                            "explanation": exp,
                            "is_info_gap": ("信息不足" in exp) or ("未填写" in exp),
                        }
                    )

            parsed_results.append(
                {
                    "policy_id": policy_id,
                    "policy_title": pol_title_map.get(policy_id, ""),
                    "match_score": score,
                    "match_level": level,
                    "recommendation": rec,
                    "condition_analysis": valid_conditions,
                    "support_summary": item.get("support_summary", ""),
                    "risk_notes": item.get("risk_notes", [])
                    if isinstance(item.get("risk_notes"), list)
                    else [],
                }
            )

        return parsed_results

    @staticmethod
    def _score_to_level(score: int) -> str:
        if score >= 80:
            return "高度匹配"
        if score >= 60:
            return "中度匹配"
        if score >= 40:
            return "低度匹配"
        return "不匹配"

    @staticmethod
    def _score_to_recommendation(score: int) -> str:
        if score >= 80:
            return "建议申报"
        if score >= 60:
            return "关注申报"
        return "暂不申报"


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)
