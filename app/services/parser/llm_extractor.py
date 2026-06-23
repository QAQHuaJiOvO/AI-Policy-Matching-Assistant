"""基于真实 LLMClient 的政策拆解器

加载 configs/prompts/policy_parse_{enterprise,individual}.txt，
单次调用 LLM 返回结构化 JSON。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

from app.core.llm_client import LLMClient
from app.services.crawler.parser import parse_date as _parse_date_str

logger = logging.getLogger(__name__)

PROMPT_DIR = Path(__file__).resolve().parents[3] / "configs" / "prompts"
ENTERPRISE_PROMPT_FILE = PROMPT_DIR / "policy_parse_enterprise.txt"
INDIVIDUAL_PROMPT_FILE = PROMPT_DIR / "policy_parse_individual.txt"


class LLMExtractor:
    """LLM 政策拆解器（真实后端）"""

    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client
        self._enterprise_prompt = self._load_prompt(ENTERPRISE_PROMPT_FILE)
        self._individual_prompt = self._load_prompt(INDIVIDUAL_PROMPT_FILE)

    def _load_prompt(self, path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8")
        except FileNotFoundError:
            logger.warning("Prompt 模板未找到: %s，使用最小默认模板", path)
            return (
                "你是政府政策分析专家。请将以下政策拆解为 JSON。"
                "\n标题: {title}\n正文: {content_text}\n"
                "请输出包含 target_audience / policy_type / support_content / confidence 字段的 JSON。"
            )

    async def extract(
        self,
        text: str,
        title: str,
        target_audience_hint: Optional[str] = None,
    ) -> tuple[dict[str, Any], float]:
        """单次调用 LLM 拆解政策

        Args:
            text: 预处理后的政策正文
            title: 政策标题
            target_audience_hint: 来源配置的 target_audience 提示（用于选 prompt）

        Returns:
            (raw_parse_result_dict, confidence)
            confidence 来自 LLM 自评字段；缺失则按 0.5 兜底
        """
        audience = target_audience_hint or "enterprise"
        template = (
            self._enterprise_prompt
            if audience == "enterprise"
            else self._individual_prompt
        )

        # 替换占位符（注意模板里用 {{ }} 转义了大括号，先恢复）
        prompt = (
            template.replace("{{", "{")
            .replace("}}", "}")
            .replace("{title}", title)
            .replace("{content_text}", text)
        )

        messages = [
            {
                "role": "system",
                "content": "你是政府政策分析专家，只输出 JSON，不要任何解释或围栏。",
            },
            {"role": "user", "content": prompt},
        ]

        try:
            raw = await self.llm.chat_completion_json(
                messages=messages,
                temperature=0.1,
                max_tokens=3000,
            )
        except Exception as e:
            logger.error("LLM 拆解失败 title=%s: %s", title[:30], e)
            return {"target_audience": audience, "policy_type": []}, 0.3

        if not isinstance(raw, dict):
            raw = {"target_audience": audience, "policy_type": []}

        # 注入 target_audience 兜底
        if not raw.get("target_audience"):
            raw["target_audience"] = audience

        conf = raw.get("confidence")
        try:
            conf = float(conf) if conf is not None else 0.5
        except (TypeError, ValueError):
            conf = 0.5
        conf = max(0.0, min(1.0, conf))

        return raw, conf
