"""Mock 政策爬虫

离线 demo 兜底实现，返回内嵌的龙岩市政策样式样本。
不发起任何网络请求。主要用于：
1. 无网络/无真实源环境的 demo
2. CRAWLER_BACKEND=mock 显式指定时
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from app.services.crawler.base import (
    PolicyCrawlerBackend,
    PolicyDetailRaw,
    PolicyListItem,
    PolicySource,
)

logger = logging.getLogger(__name__)


_MOCK_SAMPLES = [
    {
        "title": "龙岩市关于支持制造业企业高质量发展的若干措施",
        "doc_number": "龙政规〔2024〕5号",
        "department": "龙岩市人民政府",
        "publish_date": date(2024, 4, 10),
        "content": (
            "为深入实施制造业强市战略，加快推动我市制造业高质量发展，现就有关支持措施通知如下。\n"
            "一、支持企业技术改造。对符合条件的制造业企业技术改造项目，"
            "按项目设备投资额的一定比例给予补助，单个项目最高不超过500万元。\n"
            "二、培育专精特新企业。对新认定的国家级专精特新\"小巨人\"企业、"
            "省级专精特新中小企业，分别给予一次性奖励60万元、20万元。\n"
            "三、鼓励数字化转型。对被评为市级以上数字化转型标杆的企业，"
            "给予一次性奖励最高100万元。"
        ),
    },
    {
        "title": "龙岩市工业和信息化局关于组织申报2024年工业固投项目的通知",
        "doc_number": "龙工信〔2024〕18号",
        "department": "龙岩市工业和信息化局",
        "publish_date": date(2024, 5, 22),
        "content": (
            "为做好2024年市级工业固定资产投资(工业固投)项目申报工作，现将有关事项通知如下。\n"
            "一、申报条件：在我市依法注册、具有独立法人资格的工业企业，"
            "项目符合国家产业政策，2023年以来开工并形成有效投资。\n"
            "二、支持标准：按项目实际完成固定资产投资额的5%给予补助，"
            "单个项目最高不超过300万元。优先支持新材料、新能源、高端装备制造等领域。\n"
            "三、申报材料：项目申请表、企业营业执照、项目备案文件、投资明细等。"
        ),
    },
    {
        "title": "龙岩市高新技术企业培育与奖励实施办法",
        "doc_number": "龙科〔2024〕7号",
        "department": "龙岩市科技局",
        "publish_date": date(2024, 3, 8),
        "content": (
            "为加快培育高新技术企业，增强企业自主创新能力，特制定本办法。\n"
            "一、对首次认定为国家高新技术企业的，给予一次性奖励30万元；"
            "对重新认定通过的，给予10万元奖励。\n"
            "二、鼓励企业加大研发投入。高新技术企业研发费用加计扣除比例按照国家规定执行，"
            "市级财政对研发费用总额高于上年度的部分给予10%奖励，最高200万元。\n"
            "三、入库省高新技术企业培育库的，给予5万元培育资助。"
        ),
    },
    {
        "title": "龙岩市关于支持高校毕业生来岩就业创业的若干措施",
        "doc_number": "龙人社〔2024〕9号",
        "department": "龙岩市人力资源和社会保障局",
        "publish_date": date(2024, 6, 1),
        "content": (
            "为吸引更多高校毕业生来岩就业创业，制定如下措施。\n"
            "一、就业补贴。对新引进的全日制本科、硕士、博士毕业生，"
            "在岩企业稳定就业满1年后的，分别给予1万元、3万元、5万元一次性就业补贴。\n"
            "二、租房补贴。对在岩无自有住房的高校毕业生，"
            "本科、硕士、博士分别给予每月600元、800元、1000元租房补贴，补贴期最长3年。\n"
            "三、创业支持。高校毕业生首次创业正常运营满6个月以上的，"
            "给予一次性创业补贴1万元，并可申请最高30万元的创业担保贷款。"
        ),
    },
    {
        "title": "龙岩市保障性租赁住房建设与配租管理办法",
        "doc_number": "龙住建〔2024〕12号",
        "department": "龙岩市住房和城乡建设局",
        "publish_date": date(2024, 2, 28),
        "content": (
            "为加快发展保障性租赁住房，解决新市民、青年人住房困难，制定本办法。\n"
            "一、申请条件：(1)在市区无自有住房；(2)在本地合法稳定就业；"
            "(3)申请人及家庭成员在本地未享受其他住房保障政策。\n"
            "二、租金标准：保障性租赁住房租金不高于同地段同品质市场租赁住房租金的90%。\n"
            "三、配租方式：实行轮候制，优先保障新就业大学生、外来务工人员等群体。"
        ),
    },
]


class MockCrawler(PolicyCrawlerBackend):
    """Mock 政策爬虫"""

    backend_name = "mock"

    async def fetch_list(self, source: PolicySource) -> list[PolicyListItem]:
        """按 target_audience 筛选样本（企业源只返回企业类，个人源只返回个人类）"""
        # 简单地按标题关键词判定受众
        enterprise_keywords = ["制造业", "工业", "高新", "技术改造", "专精特新", "数字化"]
        items: list[PolicyListItem] = []
        for sample in _MOCK_SAMPLES:
            title = sample["title"]
            is_enterprise = any(k in title for k in enterprise_keywords)
            if source.target_audience == "enterprise" and not is_enterprise:
                continue
            if source.target_audience == "individual" and is_enterprise:
                continue
            items.append(
                PolicyListItem(
                    title=title,
                    url=f"{source.base_url}/mock/{sample['doc_number']}.html",
                    source_name=source.name,
                    publish_date=sample["publish_date"],
                    doc_number=sample["doc_number"],
                    department=sample["department"],
                )
            )
        if items:
            logger.info(
                "MockCrawler 返回 %d 条样本（源=%s）", len(items), source.name
            )
        return items

    async def fetch_detail(
        self, source: PolicySource, item: PolicyListItem
    ) -> Optional[PolicyDetailRaw]:
        """根据标题查找内嵌正文"""
        for sample in _MOCK_SAMPLES:
            if sample["title"] == item.title:
                return PolicyDetailRaw(
                    title=sample["title"],
                    content=sample["content"],
                    url=item.url,
                    doc_number=sample["doc_number"],
                    publish_date=sample["publish_date"],
                    department=sample["department"],
                )
        logger.warning("MockCrawler 找不到样本: %s", item.title)
        return None
