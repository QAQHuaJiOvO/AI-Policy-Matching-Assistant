"""SSE 事件格式化公共工具(matches / chat 流式端点共用）。

把 SSE 序列化逻辑抽到一处，避免在多个流式端点里重复。
"""

from __future__ import annotations

import json
from typing import Any


def format_sse(obj: dict[str, Any]) -> str:
    """格式化一条 SSE 事件（data: <json>\\n\\n）

    default=str：把 date 等 JSON 非原生类型（如 application_deadline）转成字符串，
    与 Redis 侧 cache_json_set 的序列化方式保持一致。
    """
    return f"data: {json.dumps(obj, ensure_ascii=False, default=str)}\n\n"
