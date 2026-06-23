"""企业工商数据同步服务

对应文档 6.4 + 11.1。
调用 EnterpriseDataService 获取工商数据，映射到 Enterprise ORM 字段。
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from app.core.enterprise_data_service import EnterpriseDataService
from app.core.exceptions import EnterpriseNotFoundError

logger = logging.getLogger(__name__)


class EnterpriseSyncService:
    """企业工商数据自动同步"""

    def __init__(self, data_service: EnterpriseDataService):
        self.data_service = data_service

    async def sync_by_name(self, name: str) -> dict[str, Any]:
        """按企业名称同步工商数据"""
        logger.info("按名称同步企业: %s", name)
        raw = await self.data_service.lookup_by_name(name)
        return self._map_to_enterprise(raw)

    async def sync_by_credit_code(self, credit_code: str) -> dict[str, Any]:
        """按统一社会信用代码同步"""
        logger.info("按信用代码同步企业: %s", credit_code)
        raw = await self.data_service.lookup_by_credit_code(credit_code)
        return self._map_to_enterprise(raw)

    async def sync(self, name: Optional[str] = None, credit_code: Optional[str] = None) -> dict[str, Any]:
        """智能同步：优先用信用代码，其次用名称"""
        if credit_code:
            return await self.sync_by_credit_code(credit_code)
        if name:
            return await self.sync_by_name(name)
        raise EnterpriseNotFoundError("未提供企业名称或信用代码")

    def _map_to_enterprise(self, api_data: dict[str, Any]) -> dict[str, Any]:
        """映射 API 数据到 Enterprise ORM 字段

        对应文档 11.1 _map_to_enterprise 方法。
        """
        return {
            "name": api_data.get("name"),
            "credit_code": api_data.get("credit_code"),
            "legal_rep": api_data.get("legal_rep"),
            "reg_capital": api_data.get("reg_capital"),
            "establish_date": api_data.get("establish_date"),
            "operating_years": api_data.get("operating_years"),
            "reg_address": api_data.get("reg_address"),
            "industry_code": api_data.get("industry_code"),
            "industry_name": api_data.get("industry_name"),
            "industry_tags": api_data.get("industry_tags") or [],
            "enterprise_status": api_data.get("enterprise_status"),
            "business_scope_detail": api_data.get("business_scope"),
            "last_synced_at": api_data.get("last_synced_at"),
            "data_source": api_data.get("data_source") or "api",
        }
