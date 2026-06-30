"""BochaClient 单测

不发真实网络请求（httpx 网络层与 LLM 全部 mock），聚焦验证：
- 博查响应文本 → LLM 抽取 → Enterprise 字段映射（含 reg_capital 单位换算、日期解析、
  operating_years 计算、data_source 标记、补充字段回填）
- _collect_context 对 webpage/answer 的解析
- 名称/信用代码一致性校验防拉错公司
- 抽取为空 → EnterpriseNotFoundError（上层降级留空）
- 工厂无 key 降级 MockEnterpriseData
- GET /enterprises/lookup 端点 found=true / found=false 两条路径
"""

from __future__ import annotations

import json
from datetime import date
from unittest.mock import AsyncMock

import pytest

from app.config import settings
from app.core.enterprise_data_service import (
    BochaClient,
    MockEnterpriseData,
    _parse_date_str,
    get_enterprise_data_service,
    reset_enterprise_data_service,
)
from app.core.exceptions import EnterpriseNotFoundError
from app.core.llm_client import LLMClient


# ============================================================
# Fakes
# ============================================================
class FakeLLM(LLMClient):
    """可编程假 LLM：忽略输入，返回预设抽取结果"""

    backend_name = "fake"

    def __init__(self, payload: dict):
        self._payload = payload

    async def chat_completion_json(self, messages, temperature=0.3, max_tokens=4096):
        return self._payload


# 博查 ai-search 成功响应（精简：1 个 webpage + 1 个 answer）
BOCHA_BODY = {
    "code": 200,
    "messages": [
        {
            "role": "assistant",
            "type": "source",
            "content_type": "webpage",
            "content": json.dumps(
                {
                    "value": [
                        {
                            "name": "宁德时代 - 企查查",
                            "summary": (
                                "统一社会信用代码: 91350900587527783P 法定代表人: 曾毓群 "
                                "注册资本: 440339.4911万元 成立日期: 2011-12-16 行业: 锂离子电池制造"
                            ),
                        }
                    ]
                },
                ensure_ascii=False,
            ),
        },
        {
            "role": "assistant",
            "type": "answer",
            "content_type": "text",
            "content": "宁德时代新能源科技股份有限公司，注册资本 440339.4911 万元，法人曾毓群。",
        },
    ],
}


# LLM 抽取结果（reg_capital 已由 LLM 按 prompt 换算为「元」）
EXTRACT_PAYLOAD = {
    "name": "宁德时代新能源科技股份有限公司",
    "credit_code": "91350900587527783P",
    "legal_rep": "曾毓群",
    "reg_capital": "4403394911",
    "establish_date": "2011-12-16",
    "reg_address": "福建省宁德市蕉城区漳湾镇新港路2号",
    "industry_name": "锂离子电池制造",
    "industry_tags": ["新能源", "动力电池"],
    "enterprise_status": "存续",
    "business_scope": "锂离子电池、动力电池系统的研发、生产和销售",
    "scale_level": "大型",
    "qualifications": ["高新技术企业"],
    "employee_count": "185839",
    "revenue_estimate": "4000亿以上",
}


def _make_client(monkeypatch, llm_payload: dict) -> BochaClient:
    """构造注入 FakeLLM + mock _bocha_search 的 BochaClient（绕过网络与真实 LLM）"""
    monkeypatch.setattr(settings, "BOCHA_API_KEY", "sk-test")
    monkeypatch.setattr(settings, "BOCHA_BASE_URL", "https://api.bocha.cn")
    client = BochaClient()
    client._llm = FakeLLM(llm_payload)
    monkeypatch.setattr(
        client, "_bocha_search", AsyncMock(return_value="some context text")
    )
    return client


# ============================================================
# 字段抽取与映射
# ============================================================
@pytest.mark.asyncio
async def test_lookup_by_name_extracts_and_maps_fields(monkeypatch):
    client = _make_client(monkeypatch, EXTRACT_PAYLOAD)

    data = await client.lookup_by_name("宁德时代")

    # 工商核心字段
    assert data["name"] == "宁德时代新能源科技股份有限公司"
    assert data["credit_code"] == "91350900587527783P"
    assert data["legal_rep"] == "曾毓群"
    # reg_capital：LLM 给的是字符串「4403394911」，_clean_extracted 转 int
    assert data["reg_capital"] == 4403394911
    assert isinstance(data["reg_capital"], int)
    # establish_date 字符串 → date
    assert data["establish_date"] == date(2011, 12, 16)
    # operating_years 由 _normalize_enterprise_data 自动算
    assert isinstance(data["operating_years"], int) and data["operating_years"] >= 13
    assert data["industry_name"] == "锂离子电池制造"
    assert data["industry_tags"] == ["新能源", "动力电池"]
    assert data["enterprise_status"] == "存续"
    assert data["business_scope"].startswith("锂离子电池")
    # 来源标记 + 同步时间
    assert data["data_source"] == "bocha"
    assert data["last_synced_at"] is not None
    # 补充字段（_normalize 不输出，由 _search_and_extract 回填供前端预览）
    assert data["scale_level"] == "大型"
    assert data["qualifications"] == ["高新技术企业"]
    assert data["employee_count"] == 185839
    assert data["revenue_estimate"] == "4000亿以上"


@pytest.mark.asyncio
async def test_revenue_estimate_numeric_normalized_to_string(monkeypatch):
    """LLM 把营收返回成数字（元）时，应转成区间字符串。

    防回归：EnterpriseLookupResponse.revenue_estimate 是 Optional[str]，
    若直接透传 int 会让 Pydantic 校验失败（端点 500）。
    """
    payload = {**EXTRACT_PAYLOAD, "revenue_estimate": 423702000000}
    client = _make_client(monkeypatch, payload)
    data = await client.lookup_by_name("宁德时代")
    assert isinstance(data["revenue_estimate"], str)
    assert "亿" in data["revenue_estimate"]


@pytest.mark.asyncio
async def test_lookup_by_credit_code_matches_exactly(monkeypatch):
    client = _make_client(monkeypatch, EXTRACT_PAYLOAD)
    data = await client.lookup_by_credit_code("91350900587527783P")
    assert data["credit_code"] == "91350900587527783P"


@pytest.mark.asyncio
async def test_lookup_by_credit_code_mismatch_raises(monkeypatch):
    """信用代码不一致 → 视为拉错，抛 NotFound（交上层降级留空）"""
    payload = {**EXTRACT_PAYLOAD, "credit_code": "91399999999999999X"}
    client = _make_client(monkeypatch, payload)
    with pytest.raises(EnterpriseNotFoundError):
        await client.lookup_by_credit_code("91350900587527783P")


@pytest.mark.asyncio
async def test_lookup_by_name_mismatch_raises(monkeypatch):
    """抽出的名称与输入完全不相关 → 抛 NotFound"""
    payload = {**EXTRACT_PAYLOAD, "name": "某某毫不相干有限公司"}
    client = _make_client(monkeypatch, payload)
    with pytest.raises(EnterpriseNotFoundError):
        await client.lookup_by_name("宁德时代")


@pytest.mark.asyncio
async def test_lookup_raises_when_llm_extracts_nothing(monkeypatch):
    """LLM 抽不出名称/信用代码 → 视为未命中"""
    client = _make_client(monkeypatch, {"industry_name": "某行业"})  # 无 name/credit_code
    with pytest.raises(EnterpriseNotFoundError):
        await client.lookup_by_name("查不到的公司")


@pytest.mark.asyncio
async def test_lookup_raises_when_bocha_returns_empty_context(monkeypatch):
    """博查返回空文本（_llm_extract 提前返回 {}）→ 未命中"""
    monkeypatch.setattr(settings, "BOCHA_API_KEY", "sk-test")
    client = BochaClient()
    client._llm = FakeLLM(EXTRACT_PAYLOAD)
    monkeypatch.setattr(client, "_bocha_search", AsyncMock(return_value=""))
    with pytest.raises(EnterpriseNotFoundError):
        await client.lookup_by_name("宁德时代")


# ============================================================
# _collect_context（博查响应解析）
# ============================================================
def test_collect_context_parses_webpage_and_answer():
    text = BochaClient._collect_context(BOCHA_BODY)
    assert "宁德时代 - 企查查" in text
    assert "91350900587527783P" in text
    assert "大模型回答" in text


def test_collect_context_handles_malformed_content():
    """content 非 JSON 字符串时跳过，不抛"""
    body = {
        "code": 200,
        "messages": [
            {"type": "source", "content_type": "webpage", "content": "not-a-json"},
            {"type": "source", "content_type": "image", "content": "{}"},
        ],
    }
    assert BochaClient._collect_context(body) == ""


# ============================================================
# _parse_date_str
# ============================================================
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("2011-12-16", date(2011, 12, 16)),
        ("2011/12/16", date(2011, 12, 16)),
        ("2011.12.16", date(2011, 12, 16)),
        ("2011年12月16日", date(2011, 12, 16)),
        ("2011年12月", date(2011, 12, 1)),
        ("not-a-date", None),
        ("", None),
    ],
)
def test_parse_date_str(raw, expected):
    assert _parse_date_str(raw) == expected


# ============================================================
# 工厂降级
# ============================================================
def test_factory_falls_back_to_mock_without_key(monkeypatch):
    """ENTERPRISE_DATA_BACKEND=bocha 但无 key → 降级 MockEnterpriseData"""
    monkeypatch.setattr(settings, "BOCHA_API_KEY", "")
    monkeypatch.setattr(settings, "ENTERPRISE_DATA_BACKEND", "bocha")
    reset_enterprise_data_service()
    svc = get_enterprise_data_service()
    assert isinstance(svc, MockEnterpriseData)


def test_factory_uses_bocha_when_key_present(monkeypatch):
    monkeypatch.setattr(settings, "BOCHA_API_KEY", "sk-test")
    monkeypatch.setattr(settings, "ENTERPRISE_DATA_BACKEND", "bocha")
    reset_enterprise_data_service()
    svc = get_enterprise_data_service()
    assert isinstance(svc, BochaClient)


# ============================================================
# GET /enterprises/lookup 端点
# ============================================================
class FakeDataService:
    """lookup 端点测试用的假企业数据服务"""

    async def lookup_by_name(self, name: str):
        if "宁德时代" in name:
            return {
                "name": "宁德时代新能源科技股份有限公司",
                "credit_code": "91350900587527783P",
                "legal_rep": "曾毓群",
                "reg_capital": 44033949110,
                "establish_date": date(2011, 12, 16),
                "operating_years": 14,
                "reg_address": "福建省宁德市蕉城区",
                "industry_name": "锂离子电池制造",
                "industry_tags": ["新能源"],
                "business_scope": "电池制造",
                "data_source": "bocha",
            }
        raise EnterpriseNotFoundError(name)

    async def lookup_by_credit_code(self, credit_code: str):
        raise EnterpriseNotFoundError(credit_code)


def _lookup_client(monkeypatch):
    from fastapi.testclient import TestClient

    from app.api.v1 import enterprises as ent_router
    from app.main import app

    monkeypatch.setattr(
        ent_router, "get_enterprise_data_service", lambda: FakeDataService()
    )
    return TestClient(app)


def test_lookup_endpoint_found(monkeypatch):
    client = _lookup_client(monkeypatch)
    r = client.get("/api/v1/enterprises/lookup", params={"name": "宁德时代"})
    assert r.status_code == 200
    body = r.json()
    assert body["found"] is True
    assert body["legal_rep"] == "曾毓群"
    assert body["credit_code"] == "91350900587527783P"
    assert body["data_source"] == "bocha"


def test_lookup_endpoint_not_found_returns_found_false(monkeypatch):
    """查不到不报错，返回 found=False（前端据此提示手填）"""
    client = _lookup_client(monkeypatch)
    r = client.get(
        "/api/v1/enterprises/lookup", params={"name": "不存在的公司xyz"}
    )
    assert r.status_code == 200
    assert r.json()["found"] is False


def test_lookup_endpoint_requires_query(monkeypatch):
    """name/credit_code 都空 → 400"""
    client = _lookup_client(monkeypatch)
    r = client.get("/api/v1/enterprises/lookup")
    assert r.status_code == 400
