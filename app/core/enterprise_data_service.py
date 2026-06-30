"""企业工商数据服务抽象层

提供：
- EnterpriseDataService ABC: lookup_by_name / lookup_by_credit_code
- MockEnterpriseData: 内置 5 家示例企业工商数据
- BochaClient: 博查 AI 搜索（真实工商信息，ai-search + LLM 抽取）
- QichachaClient: 占位骨架（留接口）
- get_enterprise_data_service(): 工厂
"""

from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from datetime import date, datetime
from typing import Any, Optional

from app.config import settings
from app.core.exceptions import EnterpriseNotFoundError
from app.core.llm_client import LLMClient, get_llm_client

logger = logging.getLogger(__name__)


class EnterpriseDataService(ABC):
    """企业工商数据服务抽象基类"""

    backend_name: str = "abstract"

    @abstractmethod
    async def lookup_by_name(self, name: str) -> dict[str, Any]:
        """按企业名称查询工商数据"""
        ...

    @abstractmethod
    async def lookup_by_credit_code(self, credit_code: str) -> dict[str, Any]:
        """按统一社会信用代码查询"""
        ...


# ---- Mock 实现：内置 5 家示例企业 ----
_MOCK_ENTERPRISES: list[dict[str, Any]] = [
    {
        "name": "宁德时代新能源科技股份有限公司",
        "credit_code": "91350900587536669K",
        "legal_rep": "曾毓群",
        "reg_capital": 10000000000,  # 100亿
        "establish_date": date(2011, 12, 16),
        "reg_address": "福建省宁德市蕉城区漳湾镇新港路2号",
        "industry_code": "C3841",
        "industry_name": "锂离子电池制造",
        "industry_tags": ["新能源", "动力电池", "储能", "锂电池"],
        "enterprise_status": "active",
        "business_scope": "锂离子电池、动力电池系统、储能系统的研发、生产和销售",
    },
    {
        "name": "华为技术有限公司",
        "credit_code": "914403001922038216",
        "legal_rep": "赵明",
        "reg_capital": 40441131820,
        "establish_date": date(1987, 9, 15),
        "reg_address": "广东省深圳市龙岗区坂田华为基地",
        "industry_code": "I6310",
        "industry_name": "软件开发",
        "industry_tags": ["信息技术", "通信设备", "5G", "芯片", "人工智能"],
        "enterprise_status": "active",
        "business_scope": "程控交换机、传输设备、数据通信设备、软件开发",
    },
    {
        "name": "福州某科技有限公司",
        "credit_code": "91350102MA33X9X123",
        "legal_rep": "林小明",
        "reg_capital": 50000000,  # 5000万
        "establish_date": date(2019, 3, 20),
        "reg_address": "福建省福州市鼓楼区软件大道89号",
        "industry_code": "I6520",
        "industry_name": "应用软件开发",
        "industry_tags": ["软件", "SaaS", "企业服务"],
        "enterprise_status": "active",
        "business_scope": "计算机软硬件开发、信息系统集成、信息技术咨询",
    },
    {
        "name": "厦门某中小企业制造有限公司",
        "credit_code": "91350200MA8XK1234F",
        "legal_rep": "陈志强",
        "reg_capital": 10000000,  # 1000万
        "establish_date": date(2020, 6, 10),
        "reg_address": "福建省厦门市集美区杏林湾路1号",
        "industry_code": "C3390",
        "industry_name": "金属制品业",
        "industry_tags": ["制造业", "金属制品", "中小企业"],
        "enterprise_status": "active",
        "business_scope": "金属制品加工、机械零部件制造",
    },
    {
        "name": "泉州某贸易有限责任公司",
        "credit_code": "91350503MA1234567X",
        "legal_rep": "黄丽华",
        "reg_capital": 5000000,  # 500万
        "establish_date": date(2021, 8, 5),
        "reg_address": "福建省泉州市丰泽区田安路",
        "industry_code": "F5190",
        "industry_name": "批发业",
        "industry_tags": ["贸易", "批发", "零售"],
        "enterprise_status": "active",
        "business_scope": "建筑材料、电子产品、日用百货的批发零售",
    },
]


def _parse_date_str(s: Any) -> Optional[date]:
    """解析 LLM/文本返回的日期字符串为 date 对象。

    支持 YYYY-MM-DD / YYYY/MM/DD / YYYY.MM.DD / YYYY年MM月DD日 等常见形态，
    解析失败返回 None（交由上层当作「信息不足」留空）。
    """
    if isinstance(s, date):
        return s
    if not isinstance(s, str):
        return None
    s = s.strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    # 兜底：年月日数字提取（覆盖「2011年12月16日」「2011年12月」等）
    m = re.match(r"(\d{4})\D+(\d{1,2})(?:\D+(\d{1,2}))?", s)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
        day = int(m.group(3)) if m.group(3) else 1
        try:
            return date(year, month, day)
        except ValueError:
            return None
    return None


def _compute_operating_years(establish: Optional[date]) -> Optional[int]:
    """计算运营年限"""
    if not establish:
        return None
    today = date.today()
    years = today.year - establish.year
    if (today.month, today.day) < (establish.month, establish.day):
        years -= 1
    return max(0, years)


def _normalize_enterprise_data(raw: dict[str, Any]) -> dict[str, Any]:
    """规范化企业工商数据"""
    return {
        "name": raw.get("name"),
        "credit_code": raw.get("credit_code"),
        "legal_rep": raw.get("legal_rep"),
        "reg_capital": raw.get("reg_capital"),
        "establish_date": raw.get("establish_date"),
        "operating_years": _compute_operating_years(raw.get("establish_date")),
        "reg_address": raw.get("reg_address"),
        "industry_code": raw.get("industry_code"),
        "industry_name": raw.get("industry_name"),
        "industry_tags": raw.get("industry_tags") or [],
        "enterprise_status": raw.get("enterprise_status"),
        "business_scope": raw.get("business_scope"),
        "last_synced_at": datetime.utcnow(),
        "data_source": raw.get("data_source") or "api",
    }


class MockEnterpriseData(EnterpriseDataService):
    """Mock 企业工商数据服务"""

    backend_name = "mock"

    def __init__(self) -> None:
        self._enterprises = [
            _normalize_enterprise_data(e) for e in _MOCK_ENTERPRISES
        ]
        logger.info("MockEnterpriseData 已初始化（%d 家企业）", len(self._enterprises))

    async def lookup_by_name(self, name: str) -> dict[str, Any]:
        name = name.strip()
        for ent in self._enterprises:
            if name in ent["name"] or ent["name"] in name:
                return ent.copy()
        # 模糊匹配
        for ent in self._enterprises:
            if any(kw in ent["name"] for kw in name.split()):
                return ent.copy()
        raise EnterpriseNotFoundError(name)

    async def lookup_by_credit_code(self, credit_code: str) -> dict[str, Any]:
        credit_code = credit_code.strip()
        for ent in self._enterprises:
            if ent["credit_code"] == credit_code:
                return ent.copy()
        raise EnterpriseNotFoundError(credit_code)


class BochaClient(EnterpriseDataService):
    """博查 AI 企业工商数据客户端

    博查是「搜索 API」而非结构化工商数据库，故流程为：
      1) 调 /v1/ai-search 拿网页摘要 + 大模型 answer；
      2) 用项目 LLM 通道（get_llm_client）从文本中抽取结构化工商字段；
      3) 经 _normalize_enterprise_data 规范化后返回。

    任意环节失败（网络/LLM/抽不到有效字段）→ 抛 EnterpriseNotFoundError，
    由上层降级为「工商字段留空」，符合「懒填写」原则。
    """

    backend_name = "bocha"

    # LLM 抽取 prompt（system）：约束输出字段、单位换算与防编造
    _EXTRACT_SYSTEM = (
        "你是工商信息抽取器。从给定的网页摘要与大模型回答中，"
        "抽取目标企业的结构化工商信息，只输出一个 JSON 对象。\n"
        "规则：\n"
        "1) 只填文本明确支持的字段，拿不准的一律填 null，禁止编造。\n"
        "2) reg_capital 统一换算为元的整数：原文为万元则乘以 10000"
        "（如 440339.4911万元 换算为 4403394911）；单位不明确或为外币则填 null。\n"
        "3) establish_date 用 YYYY-MM-DD 格式。\n"
        "4) industry_tags 为字符串数组，如 新能源、动力电池 各一项。\n"
        "5) qualifications 为字符串数组（如 高新技术企业），没有则空数组。\n"
        "输出字段：name, credit_code, legal_rep, reg_capital, establish_date, "
        "reg_address, industry_name, industry_tags, enterprise_status, "
        "business_scope, scale_level, qualifications, employee_count, revenue_estimate。"
    )

    # _normalize_enterprise_data 不输出的补充字段（预览参考用，不自动落库）
    _SUPPLEMENT_FIELDS = (
        "scale_level",
        "qualifications",
        "employee_count",
        "revenue_estimate",
    )

    def __init__(self) -> None:
        if not settings.bocha_available:
            raise ValueError("BOCHA_API_KEY 未配置")
        try:
            import httpx  # noqa: F401
        except ImportError as e:
            raise ValueError("未安装 httpx 包") from e

        self._api_key = settings.BOCHA_API_KEY
        self._base_url = settings.BOCHA_BASE_URL.rstrip("/")
        self._timeout = settings.BOCHA_SEARCH_TIMEOUT
        # 复用项目 LLM 通道（不自己造）；真实 LLM 不可用时 _llm_extract 返回空 → 降级
        self._llm: LLMClient = get_llm_client()
        logger.info(
            "BochaClient 已初始化 (base_url=%s, llm=%s)",
            self._base_url,
            self._llm.backend_name,
        )

    async def lookup_by_name(self, name: str) -> dict[str, Any]:
        """按企业名称查询：搜索 → 抽取 → 名称一致性校验"""
        name = name.strip()
        if not name:
            raise EnterpriseNotFoundError(name)
        data = await self._search_and_extract(name)
        # 防拉错公司：抽出的名称应与输入互含
        got_name = data.get("name") or ""
        if got_name and name not in got_name and got_name not in name:
            logger.warning("博查结果名称不符：输入=%s, 命中=%s", name, got_name)
            raise EnterpriseNotFoundError(name)
        return data

    async def lookup_by_credit_code(self, credit_code: str) -> dict[str, Any]:
        """按统一社会信用代码查询：搜索 → 抽取 → 信用代码精确匹配校验"""
        credit_code = credit_code.strip()
        if not credit_code:
            raise EnterpriseNotFoundError(credit_code)
        data = await self._search_and_extract(credit_code)
        got_code = (data.get("credit_code") or "").strip()
        if got_code and got_code != credit_code:
            logger.warning(
                "博查结果信用代码不符：输入=%s, 命中=%s", credit_code, got_code
            )
            raise EnterpriseNotFoundError(credit_code)
        return data

    async def _search_and_extract(self, query: str) -> dict[str, Any]:
        """调博查 ai-search + LLM 抽取 → 规范化 dict"""
        context = await self._bocha_search(query)
        extracted = await self._llm_extract(query, context)
        # 必须至少抽出名称或信用代码，否则视为未命中
        if not (extracted.get("name") or extracted.get("credit_code")):
            raise EnterpriseNotFoundError(query)
        self._clean_extracted(extracted)
        extracted["data_source"] = "bocha"
        data = _normalize_enterprise_data(extracted)
        # 补充字段（scale_level 等）_normalize_enterprise_data 不输出，这里回填供前端预览
        for k in self._SUPPLEMENT_FIELDS:
            if extracted.get(k):
                data[k] = extracted[k]
        return data

    @staticmethod
    def _clean_extracted(extracted: dict[str, Any]) -> None:
        """清洗 LLM 抽取结果：数值字段转 int、营收转区间字符串、日期字符串转 date"""
        for num_key in ("reg_capital", "employee_count"):
            val = extracted.get(num_key)
            if val is None:
                continue
            try:
                extracted[num_key] = int(round(float(val)))
            except (TypeError, ValueError):
                extracted[num_key] = None
        # revenue_estimate 落库/响应为字符串区间；LLM 常给数字（元）→ 转友好字符串
        rev = extracted.get("revenue_estimate")
        if isinstance(rev, (int, float)) and rev > 0:
            extracted["revenue_estimate"] = f"约 {round(rev / 1e8)} 亿元"
        elif rev is not None and not isinstance(rev, str):
            extracted["revenue_estimate"] = str(rev)
        raw_date = extracted.get("establish_date")
        if raw_date is not None:
            extracted["establish_date"] = _parse_date_str(raw_date)  # 失败为 None

    async def _bocha_search(self, query: str) -> str:
        """调博查 ai-search，返回拼接后的网页摘要 + answer 文本"""
        import httpx

        payload = {
            "query": (
                f"{query} 工商信息 注册资本 法定代表人 统一社会信用代码 "
                f"经营范围 注册地址 成立日期"
            ),
            "freshness": "noLimit",
            "count": 8,
            "answer": True,
            "stream": False,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        url = f"{self._base_url}/v1/ai-search"
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            body = resp.json()
        except Exception as e:
            logger.warning("博查 ai-search 调用失败: %s", e)
            raise EnterpriseNotFoundError(query) from e

        # 博查失败响应：success=false 或 code!=200（code 可能是 int 200 或 str "500"）
        code = body.get("code")
        if (code is not None and str(code) != "200") or body.get("success") is False:
            logger.warning(
                "博查 ai-search 返回异常: code=%s msg=%s",
                body.get("code"),
                body.get("msg"),
            )
            raise EnterpriseNotFoundError(query)

        return self._collect_context(body)

    @staticmethod
    def _collect_context(body: dict[str, Any]) -> str:
        """从博查响应收集 webpage 摘要 + answer 文本"""
        chunks: list[str] = []
        for msg in body.get("messages", []) or []:
            if not isinstance(msg, dict):
                continue
            mtype = msg.get("type")
            ctype = msg.get("content_type")
            content = msg.get("content")
            if not isinstance(content, str):
                continue
            if mtype == "source" and ctype == "webpage":
                # content 是 JSON 字符串，含 value[] 数组，每项有 name/snippet/summary
                try:
                    parsed = json.loads(content)
                except (json.JSONDecodeError, TypeError):
                    continue
                for item in parsed.get("value", []) or []:
                    if not isinstance(item, dict):
                        continue
                    name = item.get("name")
                    snippet = item.get("summary") or item.get("snippet")
                    if name and snippet:
                        chunks.append(f"【{name}】{snippet}")
            elif mtype == "answer" and ctype == "text":
                chunks.append(f"【大模型回答】{content}")
        return "\n".join(chunks)

    async def _llm_extract(self, query: str, context: str) -> dict[str, Any]:
        """调 LLM 从 context 抽取结构化工商字段（失败返回空 dict，交上层降级）"""
        if not context.strip():
            logger.info("博查未返回任何工商文本: %s", query)
            return {}
        messages = [
            {"role": "system", "content": self._EXTRACT_SYSTEM},
            {
                "role": "user",
                "content": (
                    f"目标企业：{query}\n\n"
                    f"以下是关于该企业的网页摘要与大模型回答，"
                    f"请从中抽取该企业的工商信息：\n\n{context}"
                ),
            },
        ]
        try:
            result = await self._llm.chat_completion_json(
                messages, temperature=0.0, max_tokens=2048
            )
        except Exception as e:
            logger.warning("博查结果 LLM 抽取失败: %s", e)
            return {}
        return result if isinstance(result, dict) else {}


class QichachaClient(EnterpriseDataService):
    """企查查 API 客户端占位骨架

    接口已定义，具体 HTTP 调用留待后续实现。
    """

    backend_name = "qichacha"

    def __init__(self) -> None:
        raise NotImplementedError(
            "QichachaClient 尚未实现。"
            "请在 .env 中设置 ENTERPRISE_DATA_BACKEND=mock 使用内置示例数据。"
        )

    async def lookup_by_name(self, name: str):
        raise NotImplementedError

    async def lookup_by_credit_code(self, credit_code: str):
        raise NotImplementedError


# ---- 工厂 ----
_enterprise_data_instance: Optional[EnterpriseDataService] = None


def get_enterprise_data_service() -> EnterpriseDataService:
    """获取企业数据服务单例"""
    global _enterprise_data_instance
    if _enterprise_data_instance is not None:
        return _enterprise_data_instance

    backend = settings.ENTERPRISE_DATA_BACKEND.lower()
    if backend == "bocha":
        try:
            _enterprise_data_instance = BochaClient()
        except Exception as e:
            # key 未配 / httpx 缺失 / LLM 初始化失败 等 → 降级 Mock，不阻断启动
            logger.warning("博查初始化失败，降级 Mock: %s", e)
            _enterprise_data_instance = MockEnterpriseData()
    elif backend == "qichacha":
        try:
            _enterprise_data_instance = QichachaClient()
        except NotImplementedError as e:
            logger.warning("企查查初始化失败，降级 Mock: %s", e)
            _enterprise_data_instance = MockEnterpriseData()
    else:
        _enterprise_data_instance = MockEnterpriseData()

    return _enterprise_data_instance


def reset_enterprise_data_service() -> None:
    """重置单例（测试用）"""
    global _enterprise_data_instance
    _enterprise_data_instance = None
