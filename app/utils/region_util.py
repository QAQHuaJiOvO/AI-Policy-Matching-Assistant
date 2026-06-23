"""地域匹配工具

中国行政区划代码为 6 位：
- 第 1-2 位: 省级（如 35=福建）
- 第 3-4 位: 市级（如 01=福州）
- 第 5-6 位: 区县级

匹配规则：政策适用的 region_scope 与用户的地域码做前缀匹配。
"""

from __future__ import annotations

from typing import Optional

# 省级代码 -> 名称（常用省份，demo 精简版）
PROVINCE_MAP = {
    "11": "北京市",
    "12": "天津市",
    "13": "河北省",
    "31": "上海市",
    "32": "江苏省",
    "33": "浙江省",
    "35": "福建省",
    "44": "广东省",
    "50": "重庆市",
    "51": "四川省",
}

# 福建省市级代码（demo 用，完整版可扩展）
FUJIAN_CITIES = {
    "3501": "福州市",
    "3502": "厦门市",
    "3503": "莆田市",
    "3504": "三明市",
    "3505": "泉州市",
    "3506": "漳州市",
    "3507": "南平市",
    "3508": "龙岩市",
    "3509": "宁德市",
}


def normalize_region_code(code: Optional[str]) -> str:
    """规范化地域码：去除空格，补全为 6 位"""
    if not code:
        return ""
    code = str(code).strip()
    # 去除可能的非数字前缀
    digits = "".join(c for c in code if c.isdigit())
    if len(digits) < 2:
        return ""
    # 补全到 6 位
    return digits.ljust(6, "0")[:6]


def get_province_code(region_code: str) -> str:
    """取省级码（前 2 位）"""
    normalized = normalize_region_code(region_code)
    return normalized[:2] if normalized else ""


def get_city_code(region_code: str) -> str:
    """取市级码（前 4 位）"""
    normalized = normalize_region_code(region_code)
    return normalized[:4] if normalized else ""


def get_region_name(region_code: str) -> str:
    """地域码转可读名称（demo 精简版）"""
    normalized = normalize_region_code(region_code)
    if not normalized:
        return ""
    province = normalized[:2]
    city = normalized[:4]

    parts = []
    if province in PROVINCE_MAP:
        parts.append(PROVINCE_MAP[province])
    if city in FUJIAN_CITIES:
        parts.append(FUJIAN_CITIES[city])

    return "".join(parts) if parts else f"地区({normalized})"


def region_match(
    user_region_code: str,
    policy_region_scope: dict | None,
) -> bool:
    """判断用户地域是否落在政策适用范围内

    policy_region_scope 示例:
        {"scope_type": "全国", "provinces": [], "cities": []}
        {"scope_type": "全省", "provinces": ["35"], "cities": []}
        {"scope_type": "全市", "provinces": ["35"], "cities": ["3501"]}
        {"scope_type": "区县", "provinces": ["35"], "cities": ["350102"]}

    匹配逻辑:
        - scope_type == "全国" -> 恒 True
        - 否则检查 provinces/cities 的前缀是否匹配用户地域码
    """
    if not policy_region_scope:
        return True  # 未限定地域 -> 默认匹配

    scope_type = (policy_region_scope.get("scope_type") or "").strip()

    # 全国适用
    if scope_type in ("全国", "nationwide", "all"):
        return True

    user_normalized = normalize_region_code(user_region_code)
    if not user_normalized:
        # 用户未填地域 -> 懒填写原则，不阻塞
        return True

    # 检查省/市级列表
    provinces = policy_region_scope.get("provinces") or []
    cities = policy_region_scope.get("cities") or []

    # 合并所有候选地域码（保留原始精度，不做 0 填充）
    # 注：若对 "35" 做 ljust(6,"0") 会变成 "350000"，反而使前缀匹配失效
    candidates = []
    for p in provinces:
        digits = "".join(c for c in str(p) if c.isdigit())
        if digits:
            candidates.append(digits)
    for c in cities:
        digits = "".join(c for c in str(c) if c.isdigit())
        if digits:
            candidates.append(digits)

    if not candidates:
        # scope_type 不是全国但没给具体地域码 -> 放宽匹配
        return True

    # 前缀匹配：政策地域码是用户地域码的前缀（或反之）
    for cand in candidates:
        if not cand:
            continue
        # 政策 "35"（省级）匹配用户 "350100"（福州市）
        if user_normalized.startswith(cand):
            return True
        # 或用户地域码是政策地域码的前缀（精度较低时）
        if cand.startswith(user_normalized):
            return True

    return False
