"""匹配结果排序器

对应文档 7.1 Step4。
主排序: match_score DESC
次排序: days_remaining ASC（截止日期近的优先）
"""

from __future__ import annotations

from typing import Any


def rank(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """排序匹配结果

    Args:
        results: 匹配结果列表

    Returns:
        排序后的列表
    """
    def sort_key(item: dict[str, Any]) -> tuple:
        score = item.get("match_score", 0) or 0
        # days_remaining: None 视为无限大（排最后），有值的优先排前
        days = item.get("days_remaining")
        if days is None:
            days_remaining_sort = 99999
        else:
            days_remaining_sort = days
        # 负分（降序），正天数（升序）
        return (-score, days_remaining_sort)

    return sorted(results, key=sort_key)
