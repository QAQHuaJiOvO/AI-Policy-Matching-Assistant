"""爬虫标题校验加固测试（可优化项 #3 根因修复）

覆盖：
1. is_valid_policy_title —— 纯日期 / 空 / 过短 / 正常 / 含日期非纯日期
2. recover_title_from_meta —— og:title 优先 / <title> 剥站点后缀 / 全无效返回 None
3. 落库闸（CrawlerService._run_source）—— 坏标题丢弃 + skipped_invalid 留痕 +
   detail.title 合法时回退 item.title（修原 `or` bug）

落库闸用 fake backend 直接驱动 _run_source，避开 yaml 源依赖与真实网络。
"""

from __future__ import annotations

from datetime import date
from typing import Optional

import pytest_asyncio
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.models import Base  # noqa: F401（确保所有模型注册）
from app.models import (  # noqa: F401
    enterprise,
    individual,
    match_result,
    notification,
    policy,
    user,
)
from app.models.policy import Policy
from app.services.crawler.base import (
    PolicyCrawlerBackend,
    PolicyDetailRaw,
    PolicyListItem,
    PolicySource,
)
from app.services.crawler.crawler_service import CrawlerService
from app.services.crawler.parser import (
    is_valid_policy_title,
    recover_title_from_meta,
)


# ============================================================
# 纯函数：is_valid_policy_title
# ============================================================
class TestIsValidPolicyTitle:
    def test_none_and_blank(self):
        assert is_valid_policy_title(None) is False
        assert is_valid_policy_title("") is False
        assert is_valid_policy_title("   ") is False
        assert is_valid_policy_title("\t\n") is False

    def test_pure_date_rejected(self):
        # 三种日期格式，整串为纯日期 → 无效（爬虫误抓的日期 / 翻页链接）
        assert is_valid_policy_title("2026-02-27") is False
        assert is_valid_policy_title("2026/3/5") is False
        assert is_valid_policy_title("2026年3月5日") is False
        assert is_valid_policy_title("27/02/2026") is False  # dmy

    def test_too_short_rejected(self):
        # 默认 min_length=4，1-3 字纯噪音拦掉
        assert is_valid_policy_title("通知") is False
        assert is_valid_policy_title("公告") is False

    def test_normal_title_accepted(self):
        assert is_valid_policy_title("福建省关于促进民营经济发展的若干措施") is True
        assert is_valid_policy_title("龙岩市高新技术企业培育与奖励实施办法") is True

    def test_title_contains_date_still_valid(self):
        # 回归用例：含日期但非纯日期 → 合法（绝不能误杀）
        assert is_valid_policy_title("关于2026年3月5日开展专项检查的通知") is True
        assert is_valid_policy_title("2026年第1号公告") is True

    def test_min_length_tunable(self):
        assert is_valid_policy_title("通知", min_length=2) is True


# ============================================================
# 纯函数：recover_title_from_meta
# ============================================================
class TestRecoverTitleFromMeta:
    def test_none_soup(self):
        assert recover_title_from_meta(None) is None

    def test_prefer_og_title(self):
        html = (
            "<html><head>"
            '<meta property="og:title" content="详情页真实标题">'
            "<title>无关内容</title>"
            "</head></html>"
        )
        soup = BeautifulSoup(html, "lxml")
        assert recover_title_from_meta(soup) == "详情页真实标题"

    def test_title_tag_strip_site_suffix(self):
        # <title> 带站点后缀 → 取第一段（标题在前），剥掉「-福建省科技厅」
        html = "<html><head><title>某政策标题-福建省科技厅</title></head></html>"
        soup = BeautifulSoup(html, "lxml")
        assert recover_title_from_meta(soup) == "某政策标题"

    def test_all_invalid_returns_none(self):
        # og:title 与 <title> 都只是纯日期 → 不引入脏数据，返回 None
        html = (
            "<html><head>"
            '<meta property="og:title" content="2026-02-27">'
            "<title>2026-02-27</title>"
            "</head></html>"
        )
        soup = BeautifulSoup(html, "lxml")
        assert recover_title_from_meta(soup) is None


# ============================================================
# 落库闸：CrawlerService._run_source
# ============================================================
class _FakeBackend(PolicyCrawlerBackend):
    """可控爬虫后端：fetch_list 返回预设条目，fetch_detail 按列表标题透传详情标题"""

    backend_name = "fake"

    def __init__(self, titles: list[tuple[str, str]]):
        # titles: [(list_title, detail_title), ...]
        self._titles = titles

    async def fetch_list(self, source: PolicySource) -> list[PolicyListItem]:
        return [
            PolicyListItem(
                title=t,
                url=f"http://fake/{i}",
                source_name=source.name,
                publish_date=date(2026, 1, 1),
            )
            for i, (t, _) in enumerate(self._titles)
        ]

    async def fetch_detail(
        self, source: PolicySource, item: PolicyListItem
    ) -> Optional[PolicyDetailRaw]:
        for t, dt in self._titles:
            if t == item.title:
                return PolicyDetailRaw(
                    title=dt,
                    content="正文内容（非空）",
                    url=item.url,
                )
        return None


def _make_source() -> PolicySource:
    return PolicySource(
        name="测试源",
        target_audience="enterprise",
        level="省级",
        region_code="35",
        region_name="福建省",
        base_url="http://fake",
        list_url="http://fake/list",
        requires_js=False,
        enabled=True,
        selectors={},
    )


@pytest_asyncio.fixture
async def session():
    """in-memory sqlite + StaticPool，对齐 conftest 风格"""
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    async with factory() as s:
        yield s
    await engine.dispose()


async def test_run_source_drops_invalid_titles(session):
    """纯日期 + 过短标题丢弃，正常标题入库，skipped_invalid 留痕"""
    titles = [
        ("福建省促进民营经济发展若干措施", "福建省促进民营经济发展若干措施"),  # 正常
        ("2026-02-27", "2026-02-27"),  # 纯日期
        ("短", "短"),  # 过短
    ]
    service = CrawlerService(session, backend=_FakeBackend(titles))
    result = await service._run_source(_make_source(), max_detail=10)

    # 入库仅 1 条（正常那条）
    rows = (await session.execute(select(Policy))).scalars().all()
    assert len(rows) == 1
    assert rows[0].title == "福建省促进民营经济发展若干措施"

    # 计数
    assert result.new_written == 1
    assert result.skipped_invalid == 2
    assert result.failed == 0

    # items 留痕：两条 skipped（message=invalid title），一条 new
    skipped = [it for it in result.items if it.status == "skipped"]
    assert len(skipped) == 2
    assert all(it.message == "invalid title" for it in skipped)
    assert len([it for it in result.items if it.status == "new"]) == 1


async def test_run_source_detail_rescues_invalid_list_title(session):
    """列表标题纯日期、但详情 detail.title 合法 → 回退用 detail.title 入库（修原 or bug）"""
    titles = [
        ("2026-02-27", "福建省关于支持制造业高质量发展的若干措施"),
    ]
    service = CrawlerService(session, backend=_FakeBackend(titles))
    result = await service._run_source(_make_source(), max_detail=10)

    rows = (await session.execute(select(Policy))).scalars().all()
    assert len(rows) == 1
    assert rows[0].title == "福建省关于支持制造业高质量发展的若干措施"
    assert result.new_written == 1
    assert result.skipped_invalid == 0
