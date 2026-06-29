"""LLM 客户端抽象层

提供：
- LLMClient ABC: 统一接口
- OpenAICompatibleClient: 通过 openai SDK 调用 Qwen/DeepSeek
- MockLLMClient: 规则兜底实现（无 API Key 时使用）
- get_llm_client(): 工厂函数，根据配置注入
"""

from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from typing import Any, Optional

from app.config import settings
from app.core.exceptions import LLMError

logger = logging.getLogger(__name__)


def _extract_balanced(text: str, start: int, open_ch: str, close_ch: str) -> str:
    """提取平衡括号的 JSON 片段

    从 start 位置开始，找到匹配的括号对。
    正确处理嵌套括号和字符串内的括号。
    """
    if start >= len(text) or text[start] != open_ch:
        return ""

    depth = 0
    in_string = False
    escape = False

    for i in range(start, len(text)):
        ch = text[i]

        if escape:
            escape = False
            continue

        if ch == "\\" and in_string:
            escape = True
            continue

        if ch == '"':
            in_string = not in_string
            continue

        if in_string:
            continue

        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[start : i + 1]

    return ""


class LLMClient(ABC):
    """LLM 客户端抽象基类"""

    backend_name: str = "abstract"

    @abstractmethod
    async def chat_completion_json(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> dict[str, Any]:
        """调用 LLM 并返回 JSON 结果

        Args:
            messages: OpenAI 格式的消息列表
            temperature: 温度参数
            max_tokens: 最大输出 token

        Returns:
            解析后的 JSON dict
        """
        ...


class OpenAICompatibleClient(LLMClient):
    """OpenAI 兼容端点客户端（支持 Qwen DashScope / DeepSeek）"""

    backend_name = "openai_compatible"

    def __init__(self) -> None:
        try:
            from openai import AsyncOpenAI
        except ImportError as e:
            raise LLMError(
                "未安装 openai 包，请运行: pip install openai"
            ) from e

        if not settings.llm_available:
            raise LLMError("LLM_API_KEY 未配置")

        self.client = AsyncOpenAI(
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_BASE_URL,
        )
        self.model = settings.LLM_MODEL

    async def chat_completion_json(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> dict[str, Any]:
        """调用 LLM 返回 JSON

        先尝试带 response_format=json_object，不支持时降级为普通调用。
        通过 settings.LLM_ENABLE_THINKING 控制 Qwen3 思考模式（默认关闭），
        经 extra_body 透传 enable_thinking（非 OpenAI 标准参数，须走 extra_body）。
        """
        # 共用基础参数；主调用 / 降级调用都基于它扩展，避免重复
        base_kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            # enable_thinking 非 OpenAI 标准参数，必须经 extra_body 透传；
            # 端点不认时会被忽略而非报错（_parse_json 另有 <think> 剥离兜底）
            "extra_body": {"enable_thinking": settings.LLM_ENABLE_THINKING},
        }

        try:
            response = await self.client.chat.completions.create(
                response_format={"type": "json_object"},
                **base_kwargs,
            )
            content = response.choices[0].message.content
            return self._parse_json(content)
        except Exception as e:
            error_str = str(e)
            # 如果是 response_format 不支持的错误，降级重试
            if (
                "response_format" in error_str
                or "json_object" in error_str
                or "unrecognized" in error_str.lower()
                or "400" in error_str
            ):
                logger.warning("response_format 不支持，降级普通调用: %s", e)
                try:
                    # 降级调用不带 response_format，但保留 thinking 控制等其余参数
                    response = await self.client.chat.completions.create(**base_kwargs)
                    content = response.choices[0].message.content
                    return self._parse_json(content)
                except Exception as e2:
                    logger.error("LLM 降级调用也失败: %s", e2)
                    raise LLMError(f"LLM 调用失败: {e2}") from e2
            logger.error("LLM 调用失败: %s", e)
            raise LLMError(f"LLM 调用失败: {e}") from e

    @staticmethod
    def _parse_json(content: str) -> dict[str, Any]:
        """容错 JSON 解析（含剥离 Qwen3 thinking 残留的 <think> 块）"""
        content = content.strip()
        # 先剥离 <think>...</think>：必须在 find("{") 之前，否则 think 内花括号会污染解析
        content = OpenAICompatibleClient._strip_thinking(content)
        # 尝试直接解析
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            pass

        # 尝试从 ```json ... ``` 块中提取
        match = re.search(r"```(?:json)?\s*(.*?)```", content, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1).strip())
            except json.JSONDecodeError:
                pass

        # 尝试找到第一个 { 和最后一个 }
        start = content.find("{")
        end = content.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(content[start : end + 1])
            except json.JSONDecodeError:
                pass

        raise LLMError(f"无法解析 LLM 输出为 JSON: {content[:200]}...")

    @staticmethod
    def _strip_thinking(content: str) -> str:
        """剥离 Qwen3 思考过程的 <think>...</think> 残留。

        覆盖三种形态（按序处理，避免互相干扰）：
          1. 闭合块：<think>xxx</think>（含多个块）
          2. 未闭合起始：<think>xxx … 到结尾（流式中断 / 截断）
          3. 未闭合结尾：开头 … </think>（起始被截，少见但无害）

        think 块内可能含 { } 等字符，故必须整段删除，而非依赖后续 find("{") 容错。
        """
        # 1) 闭合块：非贪婪 + DOTALL，逐块删除而非跨块误删
        content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL)
        # 2) 未闭合起始：<think> 到结尾（无对应 </think>）
        content = re.sub(r"<think>.*$", "", content, flags=re.DOTALL)
        # 3) 未闭合结尾：开头到 </think>（无对应 <think>）
        content = re.sub(r"^.*</think>", "", content, flags=re.DOTALL)
        return content.strip()


class MockLLMClient(LLMClient):
    """Mock LLM 客户端

    无 API Key 时的兜底实现，基于规则生成匹配结果。
    确保 demo 在离线环境也能运行。
    """

    backend_name = "mock"

    async def chat_completion_json(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> dict[str, Any]:
        """模拟 LLM 响应

        解析 system/user 消息中的政策和画像信息，
        基于字段匹配规则生成 condition_analysis。
        """
        logger.warning("使用 MockLLMClient（未配置 LLM_API_KEY）")

        # 提取最后一条 user 消息作为上下文
        user_msg = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                user_msg = msg["content"]
                break

        return self._generate_mock_response(user_msg)

    def _generate_mock_response(self, context: str) -> dict[str, Any]:
        """基于上下文生成 mock 匹配结果"""
        results = []

        # 尝试从上下文中提取 profile 和 policies JSON
        profile, policies = self._extract_data_from_prompt(context)

        if not policies:
            # 也尝试直接解析为 JSON（兼容旧格式调用）
            try:
                data = json.loads(context)
                profile = profile or data.get("profile", {})
                policies = data.get("policies", [])
            except (json.JSONDecodeError, TypeError):
                pass

        for pol in policies:
            # 确保 pol 是 dict
            if not isinstance(pol, dict):
                continue

            score = self._estimate_score(profile, pol)
            level = self._score_to_level(score)
            rec = self._score_to_recommendation(score)

            conditions = self._build_conditions(profile, pol)

            results.append(
                {
                    "policy_id": pol.get("policy_id", ""),
                    "match_score": score,
                    "match_level": level,
                    "recommendation": rec,
                    "condition_analysis": conditions,
                    "support_summary": self._extract_support(pol),
                    "risk_notes": ["基于规则推断，建议用真实 LLM 精细评估"],
                }
            )

        return {"results": results}

    @staticmethod
    def _extract_data_from_prompt(context: str) -> tuple[dict, list[dict]]:
        """从 prompt 文本中提取 profile dict 和 policies list

        使用平衡括号匹配来正确处理嵌套 JSON。
        """
        profile: dict = {}
        policies: list[dict] = []

        # 找到"### 企业画像"或"### 个人画像"标记后的第一个 JSON 对象
        # 用 ### 前缀避免匹配描述文本中的普通词
        for marker in ["### 企业画像", "### 个人画像"]:
            idx = context.find(marker)
            if idx != -1:
                brace_start = context.find("{", idx)
                if brace_start != -1:
                    json_str = _extract_balanced(context, brace_start, "{", "}")
                    if json_str:
                        try:
                            profile = json.loads(json_str)
                        except json.JSONDecodeError:
                            pass
                break

        # 找到"### 候选政策"标记后的 JSON 数组
        for marker in ["### 候选政策", "### 政策列表", "候选政策列表"]:
            idx = context.find(marker)
            if idx != -1:
                bracket_start = context.find("[", idx)
                if bracket_start != -1:
                    json_str = _extract_balanced(context, bracket_start, "[", "]")
                    if json_str:
                        try:
                            policies = json.loads(json_str)
                        except json.JSONDecodeError:
                            pass
                break

        return profile, policies

        return {"results": results}

    @staticmethod
    def _estimate_score(profile: dict, policy: dict) -> int:
        """启发式打分"""
        score = 60  # 基础分
        parse = policy.get("parse_result") or policy

        # 行业匹配加分
        industry = profile.get("industry_name") or profile.get("industry_code") or ""
        if industry:
            included = (
                (parse.get("industry_scope") or {}).get("included") or []
            )
            if not included or any(
                kw.lower() in industry.lower() for kw in included
            ):
                score += 10

        # 资质匹配加分
        quals = profile.get("qualifications") or []
        req_quals = (
            (parse.get("enterprise_requirements") or {}).get(
                "qualification_requirements"
            )
            or []
        )
        if req_quals:
            if any(q in quals for q in req_quals):
                score += 15
            else:
                score -= 15

        # 地域匹配
        region = profile.get("current_region_code") or profile.get("reg_address") or ""
        region_scope = parse.get("region_scope") or {}
        scope_type = (region_scope.get("scope_type") or "").strip()
        if scope_type in ("全国", "nationwide", "all", ""):
            score += 5
        elif region:
            score += 5

        return max(0, min(100, score))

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

    @staticmethod
    def _build_conditions(profile: dict, policy: dict) -> list[dict]:
        """构建条件分析"""
        conditions = []
        parse = policy.get("parse_result") or policy

        # 行业
        industry_scope = parse.get("industry_scope") or {}
        included = industry_scope.get("included") or []
        if included:
            ent_industry = profile.get("industry_name") or ""
            met = any(kw in ent_industry for kw in included) if ent_industry else None
            conditions.append(
                {
                    "condition": "行业要求",
                    "policy_requirement": f"包含: {', '.join(included)}",
                    "entity_status": ent_industry or "未填写",
                    "met": met if met is not None else False,
                    "explanation": (
                        f"企业行业为「{ent_industry}」，"
                        f"{'符合' if met else '需确认是否在范围内'}"
                        if ent_industry
                        else "信息不足，建议补充行业信息"
                    ),
                }
            )

        # 资质
        req_quals = (
            (parse.get("enterprise_requirements") or {}).get(
                "qualification_requirements"
            )
            or []
        )
        if req_quals:
            ent_quals = profile.get("qualifications") or []
            met = any(q in ent_quals for q in req_quals) if ent_quals else False
            conditions.append(
                {
                    "condition": "资质要求",
                    "policy_requirement": f"需具备: {', '.join(req_quals)}",
                    "entity_status": ", ".join(ent_quals) if ent_quals else "未填写",
                    "met": met,
                    "explanation": (
                        f"已具备: {', '.join(set(ent_quals) & set(req_quals))}"
                        if ent_quals and met
                        else f"暂不具备，建议申请: {', '.join(req_quals)}"
                    ),
                }
            )

        # 地域
        region_scope = parse.get("region_scope") or {}
        scope_type = (region_scope.get("scope_type") or "").strip()
        if scope_type and scope_type != "全国":
            region = profile.get("current_region_code") or profile.get("reg_address") or ""
            conditions.append(
                {
                    "condition": "地域要求",
                    "policy_requirement": scope_type,
                    "entity_status": region or "未填写",
                    "met": bool(region),
                    "explanation": (
                        f"用户地域「{region}」"
                        if region
                        else "地域信息未填写"
                    ),
                }
            )

        return conditions

    @staticmethod
    def _extract_support(policy: dict) -> str:
        parse = policy.get("parse_result") or policy
        support = parse.get("support_content") or {}
        if isinstance(support, dict):
            desc = support.get("description") or support.get("type") or ""
            amount = support.get("amount") or {}
            if isinstance(amount, dict):
                max_val = amount.get("max_value")
                if max_val:
                    return f"{desc}，最高 {max_val} 元"
            return str(desc)
        return str(support) if support else ""


# ---- 工厂 ----
_llm_client_instance: Optional[LLMClient] = None


def get_llm_client() -> LLMClient:
    """获取 LLM 客户端单例

    优先级:
        1. LLM_BACKEND == 'mock' -> MockLLMClient
        2. LLM_API_KEY 已配置 -> OpenAICompatibleClient
        3. 否则 -> MockLLMClient（日志警告）
    """
    global _llm_client_instance
    if _llm_client_instance is not None:
        return _llm_client_instance

    if settings.use_mock_llm:
        logger.warning(
            "LLM 降级为 MockLLMClient。"
            "配置 LLM_API_KEY 后可使用真实 Qwen/DeepSeek API。"
        )
        _llm_client_instance = MockLLMClient()
    else:
        try:
            _llm_client_instance = OpenAICompatibleClient()
            logger.info(
                "LLM 使用 OpenAICompatibleClient (model=%s, base_url=%s)",
                settings.LLM_MODEL,
                settings.LLM_BASE_URL,
            )
        except LLMError as e:
            logger.warning("LLM 初始化失败，降级 Mock: %s", e)
            _llm_client_instance = MockLLMClient()

    return _llm_client_instance


def reset_llm_client() -> None:
    """重置单例（测试用）"""
    global _llm_client_instance
    _llm_client_instance = None
