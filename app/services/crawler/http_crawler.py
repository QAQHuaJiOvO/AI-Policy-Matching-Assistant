"""httpx + BeautifulSoup4 政策爬虫实现

按 source.selectors 配置解析列表页和详情页。
- 列表页：list_item / link / title / date_text
- 详情页：detail_content / detail_title / detail_doc_number

JS 渲染站点（requires_js=true）直接返回空列表 + warning，不阻塞整批。
单源失败 try/except 兜底，不抛异常。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional
from urllib.parse import urljoin

import httpx

from app.config import settings
from app.services.crawler.base import (
    PolicyCrawlerBackend,
    PolicyDetailRaw,
    PolicyListItem,
    PolicySource,
)
from app.services.crawler.parser import (
    clean_html,
    extract_main_content,
    is_valid_policy_title,
    parse_date,
    recover_title_from_link,
    recover_title_from_meta,
)

logger = logging.getLogger(__name__)


class HttpxBSCrawler(PolicyCrawlerBackend):
    """httpx + BS4 政策爬虫"""

    backend_name = "httpx"

    def __init__(self) -> None:
        try:
            from bs4 import BeautifulSoup  # noqa: F401
        except ImportError as e:
            raise ImportError(
                "未安装 beautifulsoup4，请运行: pip install beautifulsoup4 lxml"
            ) from e

        self._headers = {
            "User-Agent": settings.CRAWLER_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        self._timeout = settings.CRAWLER_HTTP_TIMEOUT

    async def fetch_list(self, source: PolicySource) -> list[PolicyListItem]:
        """抓取列表页"""
        if source.requires_js:
            logger.warning(
                "源 %s requires_js=true，httpx 无法渲染，跳过", source.name
            )
            return []

        if not source.list_url:
            logger.warning("源 %s list_url 为空，跳过", source.name)
            return []

        selectors = source.selectors or {}
        list_item_sel = selectors.get("list_item")
        if not list_item_sel:
            logger.warning("源 %s 未配置 list_item 选择器，跳过", source.name)
            return []

        html = await self._fetch_html(source.list_url)
        if not html:
            return []

        try:
            from bs4 import BeautifulSoup
        except ImportError:
            logger.error("beautifulsoup4 未安装")
            return []

        try:
            soup = BeautifulSoup(html, "lxml")
        except Exception as e:
            logger.warning("源 %s HTML 解析失败（lxml），尝试 html.parser: %s", source.name, e)
            soup = BeautifulSoup(html, "html.parser")

        link_sel = selectors.get("link") or "a"
        title_sel = selectors.get("title") or selectors.get("link") or "a"
        date_sel = selectors.get("date_text")

        items: list[PolicyListItem] = []
        try:
            nodes = soup.select(list_item_sel)
        except Exception as e:
            logger.warning("源 %s list_item 选择器语法异常 '%s': %s", source.name, list_item_sel, e)
            return []

        for node in nodes:
            try:
                link_node = node.select_one(link_sel)
                if not link_node:
                    continue
                href = link_node.get("href") or ""
                title_node = node.select_one(title_sel) or link_node
                title = title_node.get_text(strip=True)
                # 标题无效（列表项首 <a> 可能是日期 / 翻页链接）时，
                # 退取 <a title> 属性挽回；仍无效交落库闸处理。
                if not is_valid_policy_title(title):
                    recovered = recover_title_from_link(link_node)
                    if recovered:
                        title = recovered
                if not title or not href:
                    continue
                # 相对 href（如 ./202606/t...htm）以列表页目录为基准，
                # 必须用 list_url 做 urljoin base；用 base_url 会丢掉子路径导致 404。
                full_url = urljoin(source.list_url or source.base_url, href)

                publish_date = None
                if date_sel:
                    date_node = node.select_one(date_sel)
                    if date_node:
                        publish_date = parse_date(date_node.get_text(strip=True))

                items.append(
                    PolicyListItem(
                        title=title,
                        url=full_url,
                        source_name=source.name,
                        publish_date=publish_date,
                        department=None,
                    )
                )
            except Exception as e:
                logger.debug("源 %s 单条解析失败: %s", source.name, e)
                continue

        logger.info("源 %s 列表抓取 %d 条", source.name, len(items))
        return items

    async def fetch_detail(
        self, source: PolicySource, item: PolicyListItem
    ) -> Optional[PolicyDetailRaw]:
        """抓取详情页正文"""
        if not item.url:
            return None

        html = await self._fetch_html(item.url, retry=1)
        if not html:
            return None

        try:
            from bs4 import BeautifulSoup
        except ImportError:
            return None

        try:
            soup = BeautifulSoup(html, "lxml")
        except Exception:
            soup = BeautifulSoup(html, "html.parser")

        selectors = source.selectors or {}
        content = extract_main_content(soup, selectors.get("detail_content"))
        if not content:
            logger.warning("源 %s 详情页正文为空: %s", source.name, item.url)
            return None

        title = item.title
        title_sel = selectors.get("detail_title")
        if title_sel:
            try:
                title_node = soup.select_one(title_sel)
                if title_node:
                    title = title_node.get_text(strip=True) or title
            except Exception:
                pass

        # 标题仍无效（如科技部 / 住建部未配 detail_title，列表标题又不可信），
        # 用详情页 og:title / <title> 元信息兜底挽回；仍无效交落库闸。
        if not is_valid_policy_title(title):
            recovered = recover_title_from_meta(soup)
            if recovered:
                title = recovered

        doc_number = None
        doc_sel = selectors.get("detail_doc_number")
        if doc_sel:
            try:
                # 支持 :eq(N) 语法
                dn_node = soup.select_one(doc_sel.split(":eq")[0]) if ":eq" in doc_sel else soup.select_one(doc_sel)
                if dn_node:
                    dn_text = dn_node.get_text(strip=True)
                    # 提取"号"结尾的文号
                    import re

                    m = re.search(r"[\u4e00-\u9fff〔（(]\d{4}[)）〕][^。;；\n]{1,30}号", dn_text)
                    if m:
                        doc_number = m.group(0)
            except Exception:
                pass

        return PolicyDetailRaw(
            title=title,
            content=clean_html(content),
            url=item.url,
            doc_number=doc_number,
            publish_date=item.publish_date,
            department=item.department,
        )

    async def _fetch_html(self, url: str, retry: int = 0) -> Optional[str]:
        """抓取单页 HTML，失败时重试一次"""
        for attempt in range(retry + 1):
            try:
                async with httpx.AsyncClient(
                    timeout=self._timeout,
                    headers=self._headers,
                    follow_redirects=True,
                ) as client:
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        logger.warning(
                            "HTTP %d 抓取失败: %s", resp.status_code, url
                        )
                        if attempt < retry:
                            await asyncio.sleep(0.5)
                            continue
                        return None
                    # 自动检测编码（政府站点常见 GB2312）。
                    # 注意：httpx 没有 apparent_encoding（那是 requests 的 API），
                    # 先看响应头 charset_encoding，再用 charset_normalizer 嗅探内容。
                    encoding = resp.charset_encoding
                    if not encoding:
                        try:
                            from charset_normalizer import from_bytes

                            det = from_bytes(resp.content).best()
                            encoding = det.encoding if det else "utf-8"
                        except Exception:
                            encoding = "utf-8"
                    resp.encoding = encoding
                    return resp.text
            except Exception as e:
                logger.warning("网络异常 %s (attempt %d): %s", url, attempt, e)
                if attempt < retry:
                    await asyncio.sleep(0.5)
                    continue
                return None
        return None
