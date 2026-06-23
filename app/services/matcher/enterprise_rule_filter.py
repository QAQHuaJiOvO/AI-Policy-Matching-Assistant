"""企业政策硬规则过滤

对应文档 7.2。
懒填写原则：用户未填写的字段不阻塞匹配（返回 True）。
"""

from __future__ import annotations

from typing import Any

from app.utils.region_util import normalize_region_code, region_match


def enterprise_rule_filter(enterprise: dict[str, Any], policy: Any) -> bool:
    """企业政策硬规则过滤

    Args:
        enterprise: 企业画像 dict（或 ORM）
        policy: 政策对象（含 parse_result）

    Returns:
        True = 通过过滤（可能匹配），False = 硬性不满足
    """
    parse = _get_parse_result(policy)
    if not parse:
        return True  # 无拆解结果 -> 放行（向量召回兜底）

    # 1. 地域匹配
    region_scope = parse.get("region_scope") or {}
    ent_region = _get(enterprise, "reg_address") or _get(enterprise, "region_code") or ""
    if not region_match(ent_region, region_scope):
        return False

    # 2. 行业匹配
    industry_scope = parse.get("industry_scope") or {}
    ent_industry_code = _get(enterprise, "industry_code") or ""
    ent_industry_name = _get(enterprise, "industry_name") or ""
    ent_industry_tags = _get(enterprise, "industry_tags") or []

    included = industry_scope.get("included") or []
    if included:
        if not _industry_match(ent_industry_code, ent_industry_name, ent_industry_tags, included):
            return False

    excluded = industry_scope.get("excluded") or []
    if excluded:
        if _industry_excluded(ent_industry_code, ent_industry_name, ent_industry_tags, excluded):
            return False

    # 3. 资质要求
    ent_req = parse.get("enterprise_requirements") or {}
    req_quals = ent_req.get("qualification_requirements") or []
    if req_quals:
        ent_quals = _get(enterprise, "qualifications") or []
        # 懒填写：未填资质不阻塞
        if ent_quals and not _has_qualifications(ent_quals, req_quals):
            return False

    # 4. 成立年限
    years_min = ent_req.get("establishment_years_min")
    if years_min:
        ent_years = _get(enterprise, "operating_years")
        # 懒填写：未填年限不阻塞
        if ent_years is not None and ent_years < years_min:
            return False

    # 5. 规模要求
    scale_req = ent_req.get("scale_requirements") or {}
    revenue_min = scale_req.get("revenue_min")
    if revenue_min:
        ent_revenue = _parse_revenue(_get(enterprise, "revenue_estimate"))
        # 懒填写
        if ent_revenue is not None and ent_revenue < revenue_min:
            return False

    employee_min = scale_req.get("employee_min")
    if employee_min:
        ent_emp = _get(enterprise, "employee_count")
        if ent_emp is not None and ent_emp < employee_min:
            return False

    return True


def _industry_match(
    ent_code: str,
    ent_name: str,
    ent_tags: list[str],
    included: list[str],
) -> bool:
    """行业匹配检查

    included 是政策要求行业列表，可能包含：
    - 行业代码前缀（如 "C38", "C3841"）
    - 行业名称关键词（如 "制造业", "新能源"）
    """
    for req in included:
        req = str(req).strip()
        if not req:
            continue

        # 代码前缀匹配
        if ent_code and req[:1].isalpha():
            if ent_code.startswith(req):
                return True

        # 名称/关键词匹配
        all_text = f"{ent_name} {' '.join(ent_tags)}".lower()
        if req.lower() in all_text:
            return True

    return False


def _industry_excluded(
    ent_code: str,
    ent_name: str,
    ent_tags: list[str],
    excluded: list[str],
) -> bool:
    """检查是否在排除行业"""
    for exc in excluded:
        exc = str(exc).strip()
        if not exc:
            continue

        if ent_code and exc[:1].isalpha() and ent_code.startswith(exc):
            return True

        all_text = f"{ent_name} {' '.join(ent_tags)}".lower()
        if exc.lower() in all_text:
            return True

    return False


def _has_qualifications(ent_quals: list[str], req_quals: list[str]) -> bool:
    """检查企业是否具备所需资质（任一即可）"""
    ent_set = {q.strip() for q in ent_quals}
    req_set = {q.strip() for q in req_quals}
    return bool(ent_set & req_set)


def _parse_revenue(revenue_str: Any) -> int | None:
    """解析营收区间字符串为最小值（元）

    示例: "50亿-100亿" -> 5000000000
          "5000万" -> 50000000
    """
    if revenue_str is None:
        return None
    if isinstance(revenue_str, (int, float)):
        return int(revenue_str)

    s = str(revenue_str).strip()
    if not s:
        return None

    # 提取数字和单位
    import re

    # 匹配 "50亿-100亿" 或 "5000万-1亿" 的下限
    match = re.match(r"(\d+(?:\.\d+)?)\s*(亿|万|千万|百万)", s)
    if not match:
        return None

    num = float(match.group(1))
    unit = match.group(2)

    multipliers = {
        "亿": 100_000_000,
        "千万": 10_000_000,
        "百万": 1_000_000,
        "万": 10_000,
    }

    return int(num * multipliers.get(unit, 1))


def _get_parse_result(policy: Any) -> dict:
    """从政策对象提取 parse_result"""
    if isinstance(policy, dict):
        return policy.get("parse_result") or policy.get("parse") or {}
    parse = getattr(policy, "parse_result", None)
    return parse or {}


def _get(obj: Any, key: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)
