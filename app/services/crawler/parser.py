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


# 政策标题校验最小长度：纯日期（10 字符）靠 _is_pure_date 正则拦截，
# 长度阈值只兜 1-3 字纯噪音，默认 4 避免误伤合法短标题；参数可调。
MIN_POLICY_TITLE_LENGTH = 4


def _is_pure_date(text: str) -> bool:
    """整串是否就是一个日期（如 '2026-02-27'、'2026年3月5日'）。

    与 parse_date 不同：parse_date 用 search 在文本里找子串日期，
    这里要求 strip 后整串恰好匹配一个日期，用于识别被 title 选择器
    误抓为标题的日期 / 翻页链接。
    """
    t = text.strip()
    if not t:
        return False
    for pattern, _ in _DATE_PATTERNS:
        m = pattern.search(t)
        if m and m.group(0) == t:
            return True
    return False


def is_valid_policy_title(
    title: Optional[str], min_length: int = MIN_POLICY_TITLE_LENGTH
) -> bool:
    """判断标题是否为合法政策标题（落库前过滤垃圾标题）。

    返回 False 的情形：None / 空 / 纯空白；整串纯日期（爬虫误抓的日期链接）；
    长度 < min_length（单字 / 双字噪音）。
    """
    if not title:
        return False
    t = title.strip()
    if len(t) < min_length:
        return False
    if _is_pure_date(t):
        return False
    return True


# 落库前「利好闸」关键词集：命中任一即视为政策含直接补贴/福利。
# 取自设计文档 4.2 政策类型分类（惠企 6 类 + 个人 8 类）+ 通用利好词。
# 仅作子串匹配（`kw in text`），故短词会自然覆盖其复合词（如「补贴」覆盖「就业补贴」），
# 具体词保留以贴合 4.2 原始分类、便于将来按类型细化。
BENEFIT_KEYWORDS: tuple[str, ...] = (
    # 通用利好词（出现即大概率有钱/福利）
    "补贴", "补助", "奖励", "贴息", "资助", "扶持", "减免", "优惠",
    "奖补", "津贴", "救助", "安家费", "贷款贴息", "补助资金",
    # 惠企具体词（设计 4.2 enterprise_policy_types）
    "高新技术企业", "专精特新", "科技型中小企业", "企业技术中心",
    "研发费用加计扣除", "加计扣除", "研发补贴", "设备补贴", "房租补贴",
    "展会补贴", "重大科技专项", "产业升级", "绿色制造", "数字化转型",
    "高层次人才", "人才补贴", "创业启动资金", "科技贷款", "担保支持",
    "上市辅导", "产业基金", "增值税优惠", "企业所得税",
    # 个人具体词（设计 4.2 individual_policy_types）
    "就业补贴", "创业扶持", "失业补助", "见习补贴", "技能培训",
    "公租房", "购房补贴", "租房补贴", "住房公积金提取", "人才公寓",
    "社保补贴", "医保报销", "养老保险", "生育保险", "助学金",
    "奖学金", "助学贷款", "培训补贴", "继续教育", "落户",
    "科研启动经费", "子女教育", "生育津贴", "育儿补贴", "产假",
    "托育补贴", "退役军人", "残疾人", "低保救助", "临时救助",
    "个税专项附加扣除",
)


def has_direct_benefit(title: Optional[str], content: Optional[str]) -> bool:
    """判断政策是否含直接补贴/福利信号（落库前利好闸）。

    标题或正文命中 ``BENEFIT_KEYWORDS`` 任一关键词即视为「有直接帮助」→ 允许入库。
    补贴信息常落在正文「支持标准/补助标准」段，故同时扫正文，避免单扫标题漏判。
    """
    text = f"{title or ''}\n{content or ''}"
    return any(kw in text for kw in BENEFIT_KEYWORDS)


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


# 政府站 <title> 标准格式为「文章标题 - 站点/栏目名」，标题在前；按常见分隔符切分
# 取第一段剥后缀。标题内部罕见分隔符，若切出过短段会被上层 is_valid_policy_title 拦下
# （宁可不挽回也不引入脏数据）。
_TITLE_SEPARATOR_RE = re.compile(r"[_\-—|：:]")


def _title_main_segment(text: str) -> str:
    """取 <title> 按分隔符切分后的第一个非空段（剥站点后缀）。"""
    for part in _TITLE_SEPARATOR_RE.split(text or ""):
        part = part.strip()
        if part:
            return part
    return ""


def recover_title_from_link(link_node: AnySoup) -> Optional[str]:
    """从列表项 <a> 的 title 属性挽回标题（政府列表页常把完整标题塞这里）。

    仅在 link 节点的可见文本被误抓为日期 / 无效时作兜底；返回的标题必过
    is_valid_policy_title 校验，否则返回 None。
    """
    if link_node is None:
        return None
    attr_title = (link_node.get("title") or "").strip()
    return attr_title if is_valid_policy_title(attr_title) else None


def recover_title_from_meta(soup: AnySoup) -> Optional[str]:
    """从详情页元信息挽回标题：og:title 优先，其次 <title>（剥站点后缀）。

    用于源未配 detail_title 或 detail_title 失效、列表标题又不可信时兜底。
    全程不返回未过 is_valid_policy_title 校验的值（避免引入带后缀的新脏数据）。
    """
    if soup is None:
        return None

    # og:title 最接近文章原标题
    og = soup.select_one('meta[property="og:title"]')
    if og:
        content = (og.get("content") or "").strip()
        if is_valid_policy_title(content):
            return content

    # <title> 标签：剥站点后缀取首段。先排除纯日期原文——否则「2026-02-27」
    # 会被分隔符切成「2026」漏过校验（既非完整日期、长度又恰好达标）。
    title_tag = soup.select_one("title")
    if title_tag:
        raw = title_tag.get_text(strip=True)
        if not _is_pure_date(raw):
            candidate = _title_main_segment(raw)
            if is_valid_policy_title(candidate):
                return candidate

    return None
