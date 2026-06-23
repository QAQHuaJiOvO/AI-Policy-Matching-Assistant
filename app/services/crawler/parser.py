"""HTML 解析工具

提供给 http_crawler 使用的纯函数：clean_html / parse_date / extract_main_content。
"""

from __future__ import annotations

import logging
import re
from datetime import date
from typing import Optional

logger = logging.getLogger(__name__)

# 常见中文日期格式
_DATE_PATTERNS = [
    # 2024-03-15 / 2024/03/15
    (re.compile(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})"), "-"),
    # 2024年03月15日 / 2024年3月5日
    (re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日"), "cn"),
    # 15/03/2024 (少见)
    (re.compile(r"(\d{1,2})[-/](\d{1,2})[-/](\d{4})"), "dmy"),
]

# 残留 HTML 实体 / 标签清理
_HTML_ENTITY_MAP = {
    "&nbsp;": " ",
    "&amp;": "&",
    "&lt;": "<",
    "&gt;": ">",
    "&quot;": '"',
    "&#39;": "'",
}

_TAG_RE = re.compile(r"<[^>]+>")
_MULTI_BLANK_RE = re.compile(r"[ \t\u3000]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def clean_html(html: str) -> str:
    """清洗 HTML 残留，得到较纯的文本"""
    if not html:
        return ""
    text = html
    for entity, repl in _HTML_ENTITY_MAP.items():
        text = text.replace(entity, repl)
    text = _TAG_RE.sub("", text)
    text = _MULTI_BLANK_RE.sub(" ", text)
    text = _MULTI_NEWLINE_RE.sub("\n\n", text)
    return text.strip()


def parse_date(text: Optional[str]) -> Optional[date]:
    """从文本中解析日期。失败返回 None。"""
    if not text:
        return None
    text = text.strip()
    for pattern, flavor in _DATE_PATTERNS:
        m = pattern.search(text)
        if not m:
            continue
        try:
            if flavor == "-":
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            elif flavor == "cn":
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            else:  # dmy
                d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            return date(y, mo, d)
        except ValueError:
            continue
    return None


def extract_main_content(soup: AnySoup, selector: Optional[str]) -> str:
    """从 BeautifulSoup 对象中按 selector 提取正文，返回纯文本"""
    if not selector:
        # 兜底：取页面中所有 <p> 文本
        paragraphs = soup.find_all("p")
        text = "\n".join(p.get_text(strip=True) for p in paragraphs if p.get_text(strip=True))
        return text

    # 处理 :eq(N) 这种 BS4 原生不支持的 jQuery 语法
    real_selector, eq_index = _split_eq(selector)
    try:
        nodes = soup.select(real_selector)
    except Exception as e:  # 选择器语法异常
        logger.warning("选择器语法异常 '%s': %s", selector, e)
        nodes = []

    if not nodes:
        return ""
    if eq_index is not None and 0 <= eq_index < len(nodes):
        nodes = [nodes[eq_index]]

    parts: list[str] = []
    for node in nodes:
        # 取节点及其后代的文本
        parts.append(node.get_text(separator="\n", strip=True))
    return "\n".join(p for p in parts if p)


def _split_eq(selector: str) -> tuple[str, Optional[int]]:
    """拆分 selector 末尾的 :eq(N) 后缀"""
    m = re.search(r":eq\((\d+)\)$", selector)
    if m:
        return selector[: m.start()].strip(), int(m.group(1))
    return selector, None


# 类型别名（避免引入 bs4 的类型依赖到模块顶部）
try:
    from bs4 import BeautifulSoup as _BS  # noqa: F401

    AnySoup = "_BS"
except Exception:  # pragma: no cover
    AnySoup = "Any"
