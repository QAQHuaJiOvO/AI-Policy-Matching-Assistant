"""信息提取测试（rule + mock llm）"""

from __future__ import annotations

from app.agent.tools import (
    ENTERPRISE_FIELDS,
    INDIVIDUAL_FIELDS,
    extract_profile,
    rule_extract_profile,
)
from app.core.llm_client import get_llm_client


def test_extract_individual_basic():
    out = rule_extract_profile(
        "我刚研究生毕业，在福州工作，月薪6000，租房住，社保1年", "individual"
    )
    assert out["current_region_code"] == "3501"
    assert out["current_region_name"] == "福州市"
    assert out["education"] == "硕士"
    assert out["employment_status"] == "employed"
    assert out["monthly_income"] == 6000
    assert out["housing_type"] == "rent"
    assert out["social_security_years"] == 1


def test_extract_money_wan():
    out = rule_extract_profile("月薪1.8万", "individual")
    assert out.get("monthly_income") == 18000


def test_extract_marital_children():
    out = rule_extract_profile("我结婚了，有孩子", "individual")
    assert out["marital_status"] == "已婚"
    assert out["has_children"] is True


def test_extract_age_graduation():
    out = rule_extract_profile("我30岁，2024年毕业，本科", "individual")
    assert out["age"] == 30
    assert out["graduation_year"] == 2024
    assert out["education"] == "本科"


def test_extract_enterprise():
    out = rule_extract_profile("我们公司是高新技术企业，营收5亿", "enterprise")
    assert out["qualifications"] == ["高新技术企业"]
    assert "5亿" in str(out.get("revenue_estimate", ""))


def test_extract_no_info_returns_empty():
    assert rule_extract_profile("今天天气不错", "individual") == {}


def test_extract_fields_in_allowed_set():
    """规则提取的个人字段必须落在 ORM 允许集合内"""
    out = rule_extract_profile(
        "我刚研究生毕业，在福州工作，月薪6000，租房住", "individual"
    )
    for k in out:
        assert k in INDIVIDUAL_FIELDS, f"非法字段: {k}"


async def test_extract_profile_mock_returns_rule_result():
    llm = get_llm_client()
    assert llm.backend_name == "mock"
    out = await extract_profile("我结婚了，搬到厦门", "individual", llm)
    assert out.get("marital_status") == "已婚"
    assert out.get("current_region_code") == "3502"
    for k in out:
        assert k in INDIVIDUAL_FIELDS


async def test_extract_enterprise_fields_filtered():
    """mock 模式下企业字段也应落在允许集合"""
    llm = get_llm_client()
    out = await extract_profile("我们是高新技术企业，营收10亿", "enterprise", llm)
    for k in out:
        assert k in ENTERPRISE_FIELDS
