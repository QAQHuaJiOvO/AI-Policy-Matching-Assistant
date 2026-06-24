"""ID 生成器

为各类实体生成带前缀的唯一 ID，便于调试和类型识别。
格式: <prefix>_<timestamp_base36>_<random_base36>
"""

from __future__ import annotations

import secrets
import time

# 前缀 -> 实体类型映射
_PREFIXES = {
    "user": "usr",
    "enterprise": "ent",
    "individual": "ind",
    "policy": "pol",
    "match": "match",
    "notification": "notif",
    "task": "task",
    "vector_ent": "vec_ent",
    "vector_ind": "vec_ind",
    "vector_pol": "vec_pol",
}


def _generate(prefix: str) -> str:
    """生成带前缀的唯一 ID"""
    ts = int(time.time() * 1000)
    # base36 编码时间戳
    ts_b36 = _to_base36(ts)
    # 6 位随机串
    rand = secrets.token_hex(4)
    return f"{prefix}_{ts_b36}_{rand}"


def _to_base36(num: int) -> str:
    """整数转 base36 字符串"""
    if num == 0:
        return "0"
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    result = []
    while num:
        num, rem = divmod(num, 36)
        result.append(chars[rem])
    return "".join(reversed(result))


# 公开 API
def gen_user_id() -> str:
    return _generate(_PREFIXES["user"])


def gen_enterprise_id() -> str:
    return _generate(_PREFIXES["enterprise"])


def gen_individual_id() -> str:
    return _generate(_PREFIXES["individual"])


def gen_policy_id() -> str:
    return _generate(_PREFIXES["policy"])


def gen_match_id() -> str:
    return _generate(_PREFIXES["match"])


def gen_notification_id() -> str:
    return _generate(_PREFIXES["notification"])


def gen_task_id() -> str:
    """生成匹配异步任务 ID（匹配任务异步化用，防客户端断开丢结果）"""
    return _generate(_PREFIXES["task"])


def gen_vector_id(entity_type: str) -> str:
    """生成向量 ID

    Args:
        entity_type: enterprise / individual / policy
    """
    key = f"vector_{entity_type}"
    return _generate(_PREFIXES.get(key, f"vec_{entity_type}"))
