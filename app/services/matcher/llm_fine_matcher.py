"""LLM 精细匹配器

对应文档 7.1 Step3 / 11.3。
每次发 5 个政策给 LLM，控制 token，失败重试 1 次，降级 MockLLM。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from app.core.llm_client import LLMClient, MockLLMClient
from app.core.exceptions import LLMError

logger = logging.getLogger(__name__)

# Prompt 模板路径
PROMPT_DIR = Path(__file__).parent.parent.parent.parent / "configs" / "prompts"
ENTERPRISE_PROMPT_FILE = PROMPT_DIR / "llm_fine_match_enterprise.txt"
INDIVIDUAL_PROMPT_FILE = PROMPT_DIR / "llm_fine_match_individual.txt"

# 每批次最多处理的政策数
BATCH_SIZE = 5


class LLMFineMatcher:
    """LLM 精细匹配"""

    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client
        self._enterprise_prompt = self._load_prompt(ENTERPRISE_PROMPT_FILE)
        self._individual_prompt = self._load_prompt(INDIVIDUAL_PROMPT_FILE)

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
    ) -> list[dict[str, Any]]:
        """批量精细匹配

        每次 BATCH_SIZE 个政策发给 LLM，控制 token。

        Returns:
            匹配结果列表
        """
        if not policies:
            return []

        all_results: list[dict[str, Any]] = []

        # 分批处理
        for i in range(0, len(policies), BATCH_SIZE):
            batch = policies[i : i + BATCH_SIZE]
            try:
                batch_results = await self._match_single_batch(
                    profile, batch, user_type, retry=0
                )
                all_results.extend(batch_results)
            except (LLMError, Exception) as e:
                logger.warning(
                    "LLM 批次 %d-%d 匹配失败: %s，降级 MockLLM",
                    i,
                    i + len(batch),
                    e,
                )
                # 降级 Mock
                mock = MockLLMClient()
                context = json.dumps(
                    {"profile": profile, "policies": batch},
                    ensure_ascii=False,
                    default=str,
                )
                mock_result = await mock.chat_completion_json(
                    messages=[{"role": "user", "content": context}]
                )
                all_results.extend(mock_result.get("results", []))

        return all_results

    async def _match_single_batch(
        self,
        profile: dict[str, Any],
        policies: list[dict[str, Any]],
        user_type: str,
        retry: int = 0,
    ) -> list[dict[str, Any]]:
        """单批次匹配（含重试）"""
        try:
            messages = self._build_match_prompt(profile, policies, user_type)
            result = await self.llm.chat_completion_json(
                messages=messages,
                temperature=0.2,
                max_tokens=4096,
            )
            return self._parse_response(result, policies)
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
            valid_conditions = []
            for c in conditions:
                if isinstance(c, dict):
                    valid_conditions.append(
                        {
                            "condition": c.get("condition", ""),
                            "policy_requirement": c.get("policy_requirement", ""),
                            "entity_status": c.get("entity_status", ""),
                            "met": bool(c.get("met", False)),
                            "explanation": c.get("explanation", ""),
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
