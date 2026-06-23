"""Mock 政策拆解器

当 settings.use_mock_llm 为 True 时由 Pipeline 选用。
基于 content_text 关键词匹配输出最小可用 parse_result，置信度 0.4 标记 needs_review。
"""

from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


# 关键词 → 政策类型 映射（企业）
_ENTERPRISE_KW = {
    "高新技术企业": ("资质认定", ["高新技术企业"]),
    "高新技术": ("资质认定", ["高新技术企业"]),
    "专精特新": ("资质认定", ["专精特新"]),
    "科技型中小企业": ("资质认定", ["资质认定"]),
    "技术改造": ("项目申报", ["项目申报"]),
    "研发": ("资金补贴", ["资金补贴"]),
    "补贴": ("资金补贴", ["资金补贴"]),
    "奖励": ("资金补贴", ["资金补贴"]),
    "补助": ("资金补贴", ["资金补贴"]),
    "数字化转型": ("项目申报", ["项目申报"]),
    "数字化": ("项目申报", ["项目申报"]),
    "上市": ("金融支持", ["金融支持"]),
    "贷款": ("金融支持", ["金融支持"]),
    "担保": ("金融支持", ["金融支持"]),
    "税收": ("税收优惠", ["税收优惠"]),
    "加计扣除": ("税收优惠", ["税收优惠"]),
    "减税": ("税收优惠", ["税收优惠"]),
    "人才": ("人才引进", ["人才引进"]),
    "高层次人才": ("人才引进", ["人才引进"]),
    "制造业": ("资金补贴", ["资金补贴"]),
    "工业": ("资金补贴", ["资金补贴"]),
}

# 关键词 → 政策类型 映射（个人）
_INDIVIDUAL_KW = {
    "租房": ("住房保障", ["住房保障"]),
    "住房": ("住房保障", ["住房保障"]),
    "公租房": ("住房保障", ["住房保障"]),
    "购房": ("住房保障", ["住房保障"]),
    "就业": ("就业扶持", ["就业扶持"]),
    "创业": ("就业扶持", ["就业扶持"]),
    "失业": ("就业扶持", ["就业扶持"]),
    "见习": ("就业扶持", ["就业扶持"]),
    "技能": ("就业扶持", ["就业扶持"]),
    "培训": ("教育资助", ["教育资助"]),
    "学历": ("教育资助", ["教育资助"]),
    "助学": ("教育资助", ["教育资助"]),
    "社保": ("社保医保", ["社保医保"]),
    "医保": ("社保医保", ["社保医保"]),
    "养老": ("社保医保", ["社保医保"]),
    "生育": ("生育福利", ["生育福利"]),
    "育儿": ("生育福利", ["生育福利"]),
    "退役军人": ("特殊群体", ["特殊群体"]),
    "残疾": ("特殊群体", ["特殊群体"]),
    "低保": ("特殊群体", ["特殊群体"]),
    "人才": ("人才政策", ["人才政策"]),
    "落户": ("人才政策", ["人才政策"]),
    "安家": ("人才政策", ["人才政策"]),
    "子女": ("人才政策", ["人才政策"]),
}


def _detect_keywords(text_lower: str, kw_map: dict) -> list[tuple[str, str]]:
    """返回 [(type_label, [policy_type]), ...] 命中列表"""
    hits: list[tuple[str, list[str]]] = []
    seen_types: set[str] = set()
    for kw, (label, types) in kw_map.items():
        if kw in text_lower:
            key = types[0]
            if key in seen_types:
                continue
            seen_types.add(key)
            hits.append((label, types))
    return hits


class MockPolicyExtractor:
    """Mock 政策拆解器"""

    backend_name = "mock"

    async def extract(
        self,
        text: str,
        title: str,
        target_audience_hint: Optional[str] = None,
    ) -> tuple[dict[str, Any], float]:
        """关键词启发式拆解

        置信度 0.4，全部标记 needs_review。
        """
        audience = target_audience_hint or "enterprise"
        full = f"{title}\n{text}".lower()

        kw_map = _ENTERPRISE_KW if audience == "enterprise" else _INDIVIDUAL_KW
        hits = _detect_keywords(full, kw_map)

        policy_types: list[str] = []
        for _label, types in hits[:3]:
            policy_types.extend(types)
        # 去重保序
        policy_types = list(dict.fromkeys(policy_types))

        # 默认值兜底
        if not policy_types:
            policy_types = ["资金补贴"] if audience == "enterprise" else ["就业扶持"]

        result: dict[str, Any] = {
            "target_audience": audience,
            "policy_type": policy_types,
            "confidence": 0.4,  # 低置信度，强制 needs_review
        }

        # 简单提取金额（如"最高 500 万元"）
        amount = _extract_amount(text)
        if amount:
            result["support_content"] = {
                "type": policy_types[0],
                "amount": {
                    "type": "max",
                    "max_value": amount,
                    "description": f"启发式匹配金额 {amount} 元",
                },
                "duration": "一次性",
            }

        # 简单提取地域
        region = _extract_region(text)
        if region:
            result["region_scope"] = region

        logger.info(
            "MockPolicyExtractor 命中 %s (title=%s, types=%s)",
            audience,
            title[:30],
            policy_types,
        )
        return result, 0.4


def _extract_amount(text: str) -> Optional[int]:
    """从文本中启发式提取金额上限"""
    import re

    # 匹配 "最高 500 万元" / "不超过 300 万元" / "一次性补助 1000 元"
    m = re.search(r"(?:最高|不超过|一次性|总额)\s*(\d+(?:\.\d+)?)\s*(亿|万|千)?元", text)
    if not m:
        return None
    try:
        v = float(m.group(1))
        unit = m.group(2)
        if unit == "亿":
            v *= 100_000_000
        elif unit == "万":
            v *= 10_000
        elif unit == "千":
            v *= 1_000
        return int(v)
    except (TypeError, ValueError):
        return None


def _extract_region(text: str) -> Optional[dict]:
    """从文本中启发式提取地域"""
    if "龙岩" in text:
        return {
            "provinces": ["35"],
            "cities": ["3508"],
            "scope_type": "全市",
        }
    if "福建" in text:
        return {"provinces": ["35"], "cities": [], "scope_type": "全省"}
    if "全国" in text or "全国性" in text:
        return {"provinces": [], "cities": [], "scope_type": "全国"}
    return None
