"""画像完整度计算器

严格对应设计文档 6.3 权重表：
- 企业: basic_info(30) / industry(15) / scale(20) / qualifications(20) / ip(10) / rd(5)
- 个人: region(20) / education(20) / employment(20) / housing(15) / income(10) / special(10) / family(5)

每个维度的字段覆盖率 × 权重 = 得分。
"""

from __future__ import annotations

from typing import Any

# ---- 权重定义（对应文档 6.3） ----
ENTERPRISE_WEIGHTS = {
    "basic_info": 30,
    "industry": 15,
    "scale": 20,
    "qualifications": 20,
    "ip": 10,
    "rd": 5,
}

INDIVIDUAL_WEIGHTS = {
    "region": 20,
    "education": 20,
    "employment": 20,
    "housing": 15,
    "income": 10,
    "special": 10,
    "family": 5,
}

# ---- 维度可读标签 ----
ENTERPRISE_LABELS = {
    "basic_info": "工商基础",
    "industry": "行业信息",
    "scale": "规模信息",
    "qualifications": "资质荣誉",
    "ip": "知识产权",
    "rd": "研发能力",
}

INDIVIDUAL_LABELS = {
    "region": "地域信息",
    "education": "学历技能",
    "employment": "就业状态",
    "housing": "住房情况",
    "income": "收入信息",
    "special": "特殊身份",
    "family": "家庭情况",
}

# ---- 各维度包含的字段 ----
ENTERPRISE_FIELDS = {
    "basic_info": [
        "name", "credit_code", "legal_rep", "reg_capital",
        "establish_date", "reg_address",
    ],
    "industry": [
        "industry_code", "industry_name", "industry_tags",
    ],
    "scale": [
        "revenue_estimate", "employee_count", "scale_level", "is_above_designated",
    ],
    "qualifications": [
        "qualifications",
    ],
    "ip": [
        "invention_patents",
    ],
    "rd": [
        "rd_ratio", "business_scope_detail",
    ],
}

INDIVIDUAL_FIELDS = {
    "region": [
        "current_region_code", "current_region_name", "hukou_region_code",
    ],
    "education": [
        "education", "graduation_school", "major",
    ],
    "employment": [
        "employment_status", "employer_name", "occupation", "social_security_years",
    ],
    "housing": [
        "housing_type", "has_house_in_city",
    ],
    "income": [
        "monthly_income", "annual_income",
    ],
    "special": [
        "special_identities",
    ],
    "family": [
        "marital_status", "has_children",
    ],
}


def _is_filled(value: Any) -> bool:
    """判断字段是否已填写"""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict)):
        return len(value) > 0
    if isinstance(value, bool):
        return True  # 布尔值总是「已填写」
    return True


def _calculate_dimension(
    fields: list[str],
    data: dict,
) -> tuple[float, list[str]]:
    """计算单个维度的填充比例

    Returns:
        (填充比例 0-1, 缺失字段列表)
    """
    total = len(fields)
    filled = 0
    missing = []

    for field in fields:
        if _is_filled(data.get(field)):
            filled += 1
        else:
            missing.append(field)

    ratio = filled / total if total > 0 else 0.0
    return ratio, missing


def calculate(profile_type: str, data: dict) -> int:
    """计算画像完整度总分（0-100）

    Args:
        profile_type: 'enterprise' 或 'individual'
        data: 画像数据 dict（通常是 ORM 的 __dict__ 或 schema dict）

    Returns:
        0-100 的整数分值
    """
    if profile_type == "enterprise":
        weights = ENTERPRISE_WEIGHTS
        fields_map = ENTERPRISE_FIELDS
    elif profile_type == "individual":
        weights = INDIVIDUAL_WEIGHTS
        fields_map = INDIVIDUAL_FIELDS
    else:
        raise ValueError(f"未知 profile_type: {profile_type}")

    total_score = 0
    for dim, weight in weights.items():
        fields = fields_map.get(dim, [])
        ratio, _ = _calculate_dimension(fields, data)
        total_score += int(ratio * weight)

    return min(100, total_score)


def get_dimension_details(
    profile_type: str,
    data: dict,
) -> list[dict]:
    """获取各维度详情

    Returns:
        [{"name", "label", "weight", "score", "filled", "missing_fields"}, ...]
    """
    if profile_type == "enterprise":
        weights = ENTERPRISE_WEIGHTS
        labels = ENTERPRISE_LABELS
        fields_map = ENTERPRISE_FIELDS
    elif profile_type == "individual":
        weights = INDIVIDUAL_WEIGHTS
        labels = INDIVIDUAL_LABELS
        fields_map = INDIVIDUAL_FIELDS
    else:
        raise ValueError(f"未知 profile_type: {profile_type}")

    details = []
    for dim, weight in weights.items():
        fields = fields_map.get(dim, [])
        ratio, missing = _calculate_dimension(fields, data)
        score = int(ratio * weight)
        details.append(
            {
                "name": dim,
                "label": labels.get(dim, dim),
                "weight": weight,
                "score": score,
                "filled": ratio >= 1.0,
                "missing_fields": missing,
            }
        )

    return details
