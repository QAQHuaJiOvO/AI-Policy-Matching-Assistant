"""画像完善引导服务

对应文档 11.2 ProfileGuideService。
按优先级返回缺失字段建议。
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.enterprise import Enterprise
from app.models.individual import Individual
from app.models.user import User
from app.services.profile import completeness_calculator
from app.services.profile.profile_service import ProfileService


# 企业引导步骤定义（field -> 元数据）
ENTERPRISE_GUIDE = {
    "revenue_estimate": {
        "label": "补充营收区间",
        "benefit": "可匹配更多资金补贴类政策",
        "priority": "high",
    },
    "employee_count": {
        "label": "填写员工人数",
        "benefit": "规模认定类政策需要此信息",
        "priority": "medium",
    },
    "scale_level": {
        "label": "选择企业规模",
        "benefit": "规上/规下政策分类需要",
        "priority": "medium",
    },
    "qualifications": {
        "label": "确认资质荣誉",
        "benefit": "资质是政策匹配的关键条件",
        "priority": "high",
    },
    "invention_patents": {
        "label": "填写专利数量",
        "benefit": "知识产权类政策匹配需要",
        "priority": "low",
    },
    "rd_ratio": {
        "label": "填写研发投入占比",
        "benefit": "高新技术企业认定需要",
        "priority": "medium",
    },
    "business_scope_detail": {
        "label": "补充经营范围细节",
        "benefit": "提升行业匹配精度",
        "priority": "low",
    },
}

# 个人引导步骤定义
INDIVIDUAL_GUIDE = {
    "current_region_code": {
        "label": "填写居住地",
        "benefit": "地域是政策匹配的首要条件",
        "priority": "high",
    },
    "education": {
        "label": "填写学历信息",
        "benefit": "人才/教育类政策需要此信息",
        "priority": "high",
    },
    "employment_status": {
        "label": "填写就业状态",
        "benefit": "就业类政策需要此信息",
        "priority": "high",
    },
    "housing_type": {
        "label": "填写住房情况",
        "benefit": "住房保障类政策需要",
        "priority": "medium",
    },
    "monthly_income": {
        "label": "填写收入信息",
        "benefit": "补贴类政策可能有收入限制",
        "priority": "medium",
    },
    "social_security_years": {
        "label": "填写社保年限",
        "benefit": "部分补贴政策有社保要求",
        "priority": "medium",
    },
    "special_identities": {
        "label": "填写特殊身份",
        "benefit": "退役军人/残疾人等有专项政策",
        "priority": "low",
    },
    "hukou_region_code": {
        "label": "填写户籍信息",
        "benefit": "部分政策有户籍要求",
        "priority": "medium",
    },
    "marital_status": {
        "label": "填写婚姻状况",
        "benefit": "生育/家庭类政策需要",
        "priority": "low",
    },
}

PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}


class ProfileGuideService:
    """画像完善引导"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_next_steps(self, user_id: str) -> dict:
        """根据当前画像完整度，返回下一步建议"""
        user = await self.db.get(User, user_id)
        if not user:
            raise NotFoundError("User", user_id)

        if user.user_type == "enterprise":
            return await self._enterprise_steps(user)
        else:
            return await self._individual_steps(user)

    async def _enterprise_steps(self, user: User) -> dict:
        ent = await self._get_enterprise(user.id)
        if not ent:
            return {
                "profile_type": "enterprise",
                "completeness": 0,
                "steps": [
                    {
                        "field": "create_enterprise",
                        "label": "添加企业",
                        "benefit": "输入企业名称或信用代码，自动同步工商信息",
                        "priority": "high",
                    }
                ],
            }

        data = ent.__dict__
        steps = []

        for field, meta in ENTERPRISE_GUIDE.items():
            value = data.get(field)
            is_filled = (
                bool(value) if value is not None and not isinstance(value, bool) else value is not None
            )
            if not is_filled:
                steps.append(
                    {
                        "field": field,
                        "label": meta["label"],
                        "benefit": meta["benefit"],
                        "priority": meta["priority"],
                    }
                )

        # 按优先级排序
        steps.sort(key=lambda s: PRIORITY_ORDER.get(s["priority"], 3))

        completeness = completeness_calculator.calculate("enterprise", data)
        return {
            "profile_type": "enterprise",
            "completeness": completeness,
            "steps": steps[:5],  # 最多返回 5 条
        }

    async def _individual_steps(self, user: User) -> dict:
        ind = await self._get_individual(user.id)
        if not ind:
            return {
                "profile_type": "individual",
                "completeness": 0,
                "steps": [
                    {
                        "field": "create_individual",
                        "label": "创建个人档案",
                        "benefit": "填写基础信息以开始匹配政策",
                        "priority": "high",
                    }
                ],
            }

        data = ind.__dict__
        steps = []

        for field, meta in INDIVIDUAL_GUIDE.items():
            value = data.get(field)
            is_filled = (
                bool(value)
                if value is not None and not isinstance(value, bool)
                else value is not None
            )
            if not is_filled:
                steps.append(
                    {
                        "field": field,
                        "label": meta["label"],
                        "benefit": meta["benefit"],
                        "priority": meta["priority"],
                    }
                )

        steps.sort(key=lambda s: PRIORITY_ORDER.get(s["priority"], 3))

        completeness = completeness_calculator.calculate("individual", data)
        return {
            "profile_type": "individual",
            "completeness": completeness,
            "steps": steps[:5],
        }

    async def _get_enterprise(self, user_id: str) -> Optional[Enterprise]:
        from sqlalchemy import select

        stmt = select(Enterprise).where(Enterprise.user_id == user_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def _get_individual(self, user_id: str) -> Optional[Individual]:
        from sqlalchemy import select

        stmt = select(Individual).where(Individual.user_id == user_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()
