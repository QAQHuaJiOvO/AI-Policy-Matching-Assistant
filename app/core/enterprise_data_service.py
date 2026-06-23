"""企业工商数据服务抽象层

提供：
- EnterpriseDataService ABC: lookup_by_name / lookup_by_credit_code
- MockEnterpriseData: 内置 5 家示例企业工商数据
- QichachaClient: 占位骨架（留接口）
- get_enterprise_data_service(): 工厂
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import date, datetime
from typing import Any, Optional

from app.config import settings
from app.core.exceptions import EnterpriseNotFoundError

logger = logging.getLogger(__name__)


class EnterpriseDataService(ABC):
    """企业工商数据服务抽象基类"""

    backend_name: str = "abstract"

    @abstractmethod
    async def lookup_by_name(self, name: str) -> dict[str, Any]:
        """按企业名称查询工商数据"""
        ...

    @abstractmethod
    async def lookup_by_credit_code(self, credit_code: str) -> dict[str, Any]:
        """按统一社会信用代码查询"""
        ...


# ---- Mock 实现：内置 5 家示例企业 ----
_MOCK_ENTERPRISES: list[dict[str, Any]] = [
    {
        "name": "宁德时代新能源科技股份有限公司",
        "credit_code": "91350900587536669K",
        "legal_rep": "曾毓群",
        "reg_capital": 10000000000,  # 100亿
        "establish_date": date(2011, 12, 16),
        "reg_address": "福建省宁德市蕉城区漳湾镇新港路2号",
        "industry_code": "C3841",
        "industry_name": "锂离子电池制造",
        "industry_tags": ["新能源", "动力电池", "储能", "锂电池"],
        "enterprise_status": "active",
        "business_scope": "锂离子电池、动力电池系统、储能系统的研发、生产和销售",
    },
    {
        "name": "华为技术有限公司",
        "credit_code": "914403001922038216",
        "legal_rep": "赵明",
        "reg_capital": 40441131820,
        "establish_date": date(1987, 9, 15),
        "reg_address": "广东省深圳市龙岗区坂田华为基地",
        "industry_code": "I6310",
        "industry_name": "软件开发",
        "industry_tags": ["信息技术", "通信设备", "5G", "芯片", "人工智能"],
        "enterprise_status": "active",
        "business_scope": "程控交换机、传输设备、数据通信设备、软件开发",
    },
    {
        "name": "福州某科技有限公司",
        "credit_code": "91350102MA33X9X123",
        "legal_rep": "林小明",
        "reg_capital": 50000000,  # 5000万
        "establish_date": date(2019, 3, 20),
        "reg_address": "福建省福州市鼓楼区软件大道89号",
        "industry_code": "I6520",
        "industry_name": "应用软件开发",
        "industry_tags": ["软件", "SaaS", "企业服务"],
        "enterprise_status": "active",
        "business_scope": "计算机软硬件开发、信息系统集成、信息技术咨询",
    },
    {
        "name": "厦门某中小企业制造有限公司",
        "credit_code": "91350200MA8XK1234F",
        "legal_rep": "陈志强",
        "reg_capital": 10000000,  # 1000万
        "establish_date": date(2020, 6, 10),
        "reg_address": "福建省厦门市集美区杏林湾路1号",
        "industry_code": "C3390",
        "industry_name": "金属制品业",
        "industry_tags": ["制造业", "金属制品", "中小企业"],
        "enterprise_status": "active",
        "business_scope": "金属制品加工、机械零部件制造",
    },
    {
        "name": "泉州某贸易有限责任公司",
        "credit_code": "91350503MA1234567X",
        "legal_rep": "黄丽华",
        "reg_capital": 5000000,  # 500万
        "establish_date": date(2021, 8, 5),
        "reg_address": "福建省泉州市丰泽区田安路",
        "industry_code": "F5190",
        "industry_name": "批发业",
        "industry_tags": ["贸易", "批发", "零售"],
        "enterprise_status": "active",
        "business_scope": "建筑材料、电子产品、日用百货的批发零售",
    },
]


def _compute_operating_years(establish: Optional[date]) -> Optional[int]:
    """计算运营年限"""
    if not establish:
        return None
    today = date.today()
    years = today.year - establish.year
    if (today.month, today.day) < (establish.month, establish.day):
        years -= 1
    return max(0, years)


def _normalize_enterprise_data(raw: dict[str, Any]) -> dict[str, Any]:
    """规范化企业工商数据"""
    return {
        "name": raw.get("name"),
        "credit_code": raw.get("credit_code"),
        "legal_rep": raw.get("legal_rep"),
        "reg_capital": raw.get("reg_capital"),
        "establish_date": raw.get("establish_date"),
        "operating_years": _compute_operating_years(raw.get("establish_date")),
        "reg_address": raw.get("reg_address"),
        "industry_code": raw.get("industry_code"),
        "industry_name": raw.get("industry_name"),
        "industry_tags": raw.get("industry_tags") or [],
        "enterprise_status": raw.get("enterprise_status"),
        "business_scope": raw.get("business_scope"),
        "last_synced_at": datetime.utcnow(),
        "data_source": "api",
    }


class MockEnterpriseData(EnterpriseDataService):
    """Mock 企业工商数据服务"""

    backend_name = "mock"

    def __init__(self) -> None:
        self._enterprises = [
            _normalize_enterprise_data(e) for e in _MOCK_ENTERPRISES
        ]
        logger.info("MockEnterpriseData 已初始化（%d 家企业）", len(self._enterprises))

    async def lookup_by_name(self, name: str) -> dict[str, Any]:
        name = name.strip()
        for ent in self._enterprises:
            if name in ent["name"] or ent["name"] in name:
                return ent.copy()
        # 模糊匹配
        for ent in self._enterprises:
            if any(kw in ent["name"] for kw in name.split()):
                return ent.copy()
        raise EnterpriseNotFoundError(name)

    async def lookup_by_credit_code(self, credit_code: str) -> dict[str, Any]:
        credit_code = credit_code.strip()
        for ent in self._enterprises:
            if ent["credit_code"] == credit_code:
                return ent.copy()
        raise EnterpriseNotFoundError(credit_code)


class QichachaClient(EnterpriseDataService):
    """企查查 API 客户端占位骨架

    接口已定义，具体 HTTP 调用留待后续实现。
    """

    backend_name = "qichacha"

    def __init__(self) -> None:
        raise NotImplementedError(
            "QichachaClient 尚未实现。"
            "请在 .env 中设置 ENTERPRISE_DATA_BACKEND=mock 使用内置示例数据。"
        )

    async def lookup_by_name(self, name: str):
        raise NotImplementedError

    async def lookup_by_credit_code(self, credit_code: str):
        raise NotImplementedError


# ---- 工厂 ----
_enterprise_data_instance: Optional[EnterpriseDataService] = None


def get_enterprise_data_service() -> EnterpriseDataService:
    """获取企业数据服务单例"""
    global _enterprise_data_instance
    if _enterprise_data_instance is not None:
        return _enterprise_data_instance

    backend = settings.ENTERPRISE_DATA_BACKEND.lower()
    if backend == "qichacha":
        try:
            _enterprise_data_instance = QichachaClient()
        except NotImplementedError as e:
            logger.warning("企查查初始化失败，降级 Mock: %s", e)
            _enterprise_data_instance = MockEnterpriseData()
    else:
        _enterprise_data_instance = MockEnterpriseData()

    return _enterprise_data_instance


def reset_enterprise_data_service() -> None:
    """重置单例（测试用）"""
    global _enterprise_data_instance
    _enterprise_data_instance = None
