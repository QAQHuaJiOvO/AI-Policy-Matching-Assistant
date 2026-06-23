"""个人政策硬规则过滤

对应文档 7.3。
懒填写原则：用户未填写的字段不阻塞匹配。
"""

from __future__ import annotations

from typing import Any

from app.utils.region_util import region_match

# 学历等级排序
EDUCATION_ORDER = ["初中", "高中", "中专", "大专", "本科", "硕士", "博士"]


def individual_rule_filter(individual: dict[str, Any], policy: Any) -> bool:
    """个人政策硬规则过滤

    Returns:
        True = 通过过滤
    """
    parse = _get_parse_result(policy)
    if not parse:
        return True

    # 1. 地域
    region_scope = parse.get("region_scope") or {}
    current_region = _get(individual, "current_region_code") or ""
    if not region_match(current_region, region_scope):
        return False

    pers_req = parse.get("personal_requirements") or {}

    # 2. 年龄
    age_min = pers_req.get("age_min")
    age_max = pers_req.get("age_max")
    ind_age = _get(individual, "age")
    if ind_age is not None:
        if age_min and ind_age < age_min:
            return False
        if age_max and ind_age > age_max:
            return False

    # 3. 学历
    edu_min = pers_req.get("education_min")
    if edu_min:
        ind_edu = _get(individual, "education")
        # 懒填写：未填学历不阻塞
        if ind_edu and not _education_meets(ind_edu, edu_min):
            return False

    # 4. 就业状态
    emp_req = pers_req.get("employment_status")
    if emp_req:
        ind_emp = _get(individual, "employment_status")
        if ind_emp:
            if isinstance(emp_req, list):
                if ind_emp not in emp_req:
                    return False
            elif ind_emp != emp_req:
                return False

    # 5. 户籍要求
    hukou_req = pers_req.get("hukou_requirement")
    if hukou_req and "本地" in str(hukou_req):
        hukou_code = _get(individual, "hukou_region_code") or ""
        current_code = _get(individual, "current_region_code") or ""
        # 懒填写：两个都填了才判断
        if hukou_code and current_code:
            if not _region_prefix_match(hukou_code, current_code):
                return False

    # 6. 收入上限
    income_max = pers_req.get("income_max")
    if income_max:
        ind_income = _get(individual, "annual_income") or _get(individual, "monthly_income")
        if ind_income is not None:
            # 如果是月收入，乘 12 估算年化
            annualized = ind_income * 12 if _get(individual, "annual_income") is None else ind_income
            if annualized > income_max:
                return False

    # 7. 社保年限
    ss_min = pers_req.get("social_security_years_min")
    if ss_min:
        ind_ss = _get(individual, "social_security_years")
        if ind_ss is not None and ind_ss < ss_min:
            return False

    # 8. 住房要求
    housing_req = pers_req.get("housing_requirement")
    if housing_req and "无自有" in str(housing_req):
        has_house = _get(individual, "has_house_in_city")
        # 懒填写
        if has_house is True:
            return False

    # 9. 特殊身份
    special_req = pers_req.get("special_identity")
    if special_req:
        ind_special = _get(individual, "special_identities") or []
        # 懒填写：未填不阻塞
        if ind_special:
            if not any(s in ind_special for s in special_req):
                return False

    # 10. 婚姻状况
    marital_req = pers_req.get("marital_status")
    if marital_req:
        ind_marital = _get(individual, "marital_status")
        if ind_marital and ind_marital != marital_req:
            return False

    return True


def _education_meets(actual: str, required: str) -> bool:
    """检查学历是否达到要求（等级比较）"""
    actual_idx = _edu_index(actual)
    required_idx = _edu_index(required)

    if actual_idx < 0 or required_idx < 0:
        # 无法识别的学历，做模糊匹配
        return required in actual or actual in required

    return actual_idx >= required_idx


def _edu_index(edu: str) -> int:
    """获取学历在等级表中的索引"""
    edu = edu.strip()
    for i, e in enumerate(EDUCATION_ORDER):
        if e in edu or edu in e:
            return i
    return -1


def _region_prefix_match(code1: str, code2: str) -> bool:
    """地域码前缀匹配（判断是否同一地区）"""
    from app.utils.region_util import normalize_region_code

    c1 = normalize_region_code(code1)
    c2 = normalize_region_code(code2)
    if not c1 or not c2:
        return True  # 无法判断，放行

    # 至少省级匹配
    return c1[:2] == c2[:2]


def _get_parse_result(policy: Any) -> dict:
    if isinstance(policy, dict):
        return policy.get("parse_result") or {}
    parse = getattr(policy, "parse_result", None)
    return parse or {}


def _get(obj: Any, key: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)
