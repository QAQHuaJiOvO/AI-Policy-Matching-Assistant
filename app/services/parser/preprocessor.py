"""政策文本预处理

提供给 LLM 前的清洗：
- 去 HTML 残留（&nbsp; / 漏网标签）
- 折叠空白、统一全角标点
- 截断到 ~6000 字符（Qwen 上下文预算）
"""

from __future__ import annotations

import re

_MAX_LEN = 6000

_TAG_RE = re.compile(r"<[^>]+>")
_ENTITY_RE = re.compile(r"&(?:nbsp|amp|lt|gt|quot|#39);")
_MULTI_BLANK_RE = re.compile(r"[ \t\u3000]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")

# 全角标点 -> 半角（仅最常用几个）
_FULLWIDTH_MAP = str.maketrans(
    {
        "，": ",",
        "。": ".",
        "：": ":",
        "；": ";",
        "（": "(",
        "）": ")",
        "【": "[",
        "】": "]",
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
    }
)


def preprocess(text: str) -> str:
    """清洗政策文本并截断"""
    if not text:
        return ""

    # 1. 去 HTML 实体
    text = _ENTITY_RE.sub(" ", text)
    # 2. 去残留标签
    text = _TAG_RE.sub("", text)
    # 3. 全角标点统一（注：保留中文标点更利于 LLM 理解，此处只去除多余空白）
    # 这里不做强制替换以避免破坏原文语义
    text = text.translate(_FULLWIDTH_MAP) if False else text
    # 4. 折叠空白
    text = _MULTI_BLANK_RE.sub(" ", text)
    text = _MULTI_NEWLINE_RE.sub("\n\n", text)
    text = text.strip()

    # 5. 截断（保留头部，留足 LLM 输出预算）
    if len(text) > _MAX_LEN:
        text = text[:_MAX_LEN] + "\n...(正文已截断)"

    return text
