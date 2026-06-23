"""政策爬虫后端抽象层

定义 PolicySource / PolicyListItem / PolicyDetailRaw 数据结构，
以及 PolicyCrawlerBackend ABC。遵循项目一贯的 ABC + Real + Mock + Factory 单例模式。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import Optional


@dataclass
class PolicySource:
    """单个政策来源配置（对应 YAML 的一项）"""

    name: str
    target_audience: str  # enterprise / individual
    level: str
    region_code: str
    region_name: str
    base_url: str
    list_url: str
    requires_js: bool = False
    enabled: bool = True
    selectors: dict = field(default_factory=dict)


@dataclass
class PolicyListItem:
    """列表页解析得到的政策条目"""

    title: str
    url: str
    source_name: str
    publish_date: Optional[date] = None
    doc_number: Optional[str] = None
    department: Optional[str] = None


@dataclass
class PolicyDetailRaw:
    """详情页原始数据"""

    title: str
    content: str
    url: str
    doc_number: Optional[str] = None
    publish_date: Optional[date] = None
    department: Optional[str] = None


class PolicyCrawlerBackend(ABC):
    """政策爬虫后端抽象基类"""

    backend_name: str = "abstract"

    @abstractmethod
    async def fetch_list(self, source: PolicySource) -> list[PolicyListItem]:
        """抓取列表页，返回条目列表（不含正文）"""
        ...

    @abstractmethod
    async def fetch_detail(
        self, source: PolicySource, item: PolicyListItem
    ) -> Optional[PolicyDetailRaw]:
        """抓取详情页正文。失败返回 None。"""
        ...
