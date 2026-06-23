"""LLM 拆解结果后校验

对 LLM 返回的 parse_result 做强制类型转换、白名单校验、字段补全。
低置信度（<0.5）的标记 needs_review。
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any, Optional

from app.services.crawler.parser import parse_date as _parse_date_str

logger = logging.getLogger(__name__)

# 政策类型白名单（按设计 4.2）
ENTERPRISE_POLICY_TYPES = {
    "资金补贴",
    "税收优惠",
    "资质认定",
    "项目申报",
    "人才引进",
    "金融支持",
}

INDIVIDUAL_POLICY_TYPES = {
    "就业扶持",
    "住房保障",
    "社保医保",
    "教育资助",
    "人才政策",
    "生育福利",
    "特殊群体",
    "税收优惠",
}

NEEDS_REVIEW_THRESHOLD = 0.5


def _to_float(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _to_int(v: Any) -> Optional[int]:
    f = _to_float(v)
    if f is None:
        return None
    return int(f)


def _filter_list_by_set(items: Any, allowed: set[str]) -> list[str]:
    if not isinstance(items, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for it in items:
        if isinstance(it, str) and it in allowed and it not in seen:
            out.append(it)
            seen.add(it)
    return out


def _coerce_deadline(v: Any) -> Optional[str]:
    """统一截止日期为 YYYY-MM-DD 字符串，无法解析时返回 None"""
    if not v:
        return None
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, str):
        d = _parse_date_str(v)
        return d.isoformat() if d else None
    return None


def validate(
    raw: dict[str, Any], target_audience_hint: Optional[str]
) -> tuple[dict[str, Any], float, bool]:
    """校验并标准化 LLM 输出

    Args:
        raw: LLM 返回的 JSON dict
        target_audience_hint: 爬虫源给出的 target_audience 提示

    Returns:
        (clean_result, confidence, needs_review)
    """
    if not isinstance(raw, dict):
        raw = {}

    # 1. target_audience
    ta = raw.get("target_audience") or target_audience_hint
    if ta not in ("enterprise", "individual"):
        # 兜底：按白名单枚举匹配的 policy_type 推断
        ta = "enterprise"  # 默认
    clean: dict[str, Any] = {"target_audience": ta}

    # 2. policy_type
    ptype_raw = raw.get("policy_type") or []
    if not isinstance(ptype_raw, list):
        ptype_raw = [ptype_raw] if isinstance(ptype_raw, str) else []
    allowed = ENTERPRISE_POLICY_TYPES if ta == "enterprise" else INDIVIDUAL_POLICY_TYPES
    valid_types = _filter_list_by_set(ptype_raw, allowed)
    clean["policy_type"] = valid_types

    # 3. industry_scope（仅企业）
    if ta == "enterprise":
        ind = raw.get("industry_scope") or {}
        clean["industry_scope"] = {
            "included": _as_str_list(ind.get("included") if isinstance(ind, dict) else None),
            "excluded": _as_str_list(ind.get("excluded") if isinstance(ind, dict) else None),
            "description": _as_str(ind.get("description") if isinstance(ind, dict) else None),
        }

    # 4. region_scope
    rs = raw.get("region_scope") or {}
    if isinstance(rs, dict):
        clean["region_scope"] = {
            "provinces": _as_str_list(rs.get("provinces")),
            "cities": _as_str_list(rs.get("cities")),
            "scope_type": _as_str(rs.get("scope_type")),
        }
    else:
        clean["region_scope"] = {"provinces": [], "cities": [], "scope_type": ""}

    # 5. requirements
    if ta == "enterprise":
        req = raw.get("enterprise_requirements") or {}
        if not isinstance(req, dict):
            req = {}
        scale = req.get("scale_requirements") or {}
        if not isinstance(scale, dict):
            scale = {}
        ip = req.get("ip_requirements") or {}
        if not isinstance(ip, dict):
            ip = {}
        clean["enterprise_requirements"] = {
            "registration_requirement": _as_str(req.get("registration_requirement")),
            "scale_requirements": {
                "revenue_min": _to_int(scale.get("revenue_min")),
                "employee_min": _to_int(scale.get("employee_min")),
            },
            "qualification_requirements": _as_str_list(req.get("qualification_requirements")),
            "establishment_years_min": _to_int(req.get("establishment_years_min")),
            "ip_requirements": {
                "invention_patent_min": _to_int(ip.get("invention_patent_min")),
            },
            "other_requirements": _as_str_list(req.get("other_requirements")),
        }
    else:
        preq = raw.get("personal_requirements") or {}
        if not isinstance(preq, dict):
            preq = {}
        clean["personal_requirements"] = {
            "age_min": _to_int(preq.get("age_min")),
            "age_max": _to_int(preq.get("age_max")),
            "education_min": _as_str(preq.get("education_min")) or None,
            "employment_status": _as_str_list(preq.get("employment_status")),
            "hukou_requirement": _as_str(preq.get("hukou_requirement")) or None,
            "income_max": _to_int(preq.get("income_max")),
            "social_security_years_min": _to_int(preq.get("social_security_years_min")),
            "housing_requirement": _as_str(preq.get("housing_requirement")) or None,
            "special_identity": _as_str_list(preq.get("special_identity")),
            "marital_status": _as_str(preq.get("marital_status")) or None,
            "dependents_requirement": _as_str(preq.get("dependents_requirement")) or None,
        }

    # 6. support_content
    sc = raw.get("support_content") or {}
    if not isinstance(sc, dict):
        sc = {}
    amt = sc.get("amount") or {}
    if not isinstance(amt, dict):
        amt = {}
    clean["support_content"] = {
        "type": _as_str(sc.get("type")) or None,
        "amount": {
            "type": _as_str(amt.get("type")) or None,
            "max_value": _to_float(amt.get("max_value")),
            "value": _to_float(amt.get("value")),
            "description": _as_str(amt.get("description")) or None,
        },
        "duration": _as_str(sc.get("duration")) or None,
    }

    # 7. application_info
    ai = raw.get("application_info") or {}
    if not isinstance(ai, dict):
        ai = {}
    clean["application_info"] = {
        "application_deadline": _coerce_deadline(ai.get("application_deadline")),
        "accepting_department": _as_str(ai.get("accepting_department")) or None,
        "application_method": _as_str(ai.get("application_method")) or None,
        "required_materials": _as_str_list(ai.get("required_materials")),
    }

    # 8. confidence + needs_review
    conf = _to_float(raw.get("confidence"))
    if conf is None:
        conf = 0.4  # 未自评则按低置信度
    conf = max(0.0, min(1.0, conf))

    needs_review = conf < NEEDS_REVIEW_THRESHOLD or not valid_types
    return clean, conf, needs_review


# ---- 内部工具 ----
def _as_str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    return str(v).strip()


def _as_str_list(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, list):
        return [str(x).strip() for x in v if x is not None and str(x).strip()]
    if isinstance(v, str):
        return [v.strip()] if v.strip() else []
    return []
