"""画像编排服务

对应文档 6.1 / 6.2 的完整画像构建流程：
创建/更新 -> 同步工商（企业） -> 计算完整度 -> 更新 User -> 向量化
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.embedding_client import EmbeddingClient
from app.core.enterprise_data_service import EnterpriseDataService
from app.core.exceptions import EnterpriseNotFoundError, NotFoundError
from app.core.vector_store import VectorStore
from app.models.enterprise import Enterprise
from app.models.individual import Individual
from app.models.user import User
from app.services.profile import completeness_calculator
from app.services.profile.enterprise_sync_service import EnterpriseSyncService
from app.services.profile.profile_vectorizer import ProfileVectorizer
from app.utils.id_gen import gen_enterprise_id, gen_individual_id, gen_user_id

logger = logging.getLogger(__name__)


class ProfileService:
    """画像服务（编排）"""

    def __init__(
        self,
        db: AsyncSession,
        data_service: EnterpriseDataService,
        embedding_client: EmbeddingClient,
        vector_store: VectorStore,
    ):
        self.db = db
        self.sync_service = EnterpriseSyncService(data_service)
        self.vectorizer = ProfileVectorizer(embedding_client, vector_store)

    # ---- 用户 ----
    async def create_user(
        self,
        name: Optional[str] = None,
        phone: Optional[str] = None,
        region_code: Optional[str] = None,
        user_type: str = "enterprise",
    ) -> User:
        """创建基础用户"""
        user = User(
            id=gen_user_id(),
            name=name,
            phone=phone,
            region_code=region_code,
            user_type=user_type,
            profile_completeness=0,
            last_login_at=datetime.utcnow(),
        )
        self.db.add(user)
        await self.db.flush()
        return user

    async def get_user(self, user_id: str) -> User:
        result = await self.db.get(User, user_id)
        if not result:
            raise NotFoundError("User", user_id)
        return result

    # ---- 企业 ----
    async def create_enterprise(
        self,
        user_id: Optional[str] = None,
        name: Optional[str] = None,
        credit_code: Optional[str] = None,
    ) -> tuple[Enterprise, dict]:
        """添加企业（自动同步工商数据）

        对应文档 10.2 添加企业 API。

        Returns:
            (enterprise, sync_info) - sync_info 含同步的工商数据和建议
        """
        # 1. 确保 user 存在
        if user_id:
            user = await self.get_user(user_id)
        else:
            user = await self.create_user(name=name, user_type="enterprise")
            user_id = user.id

        if user.user_type != "enterprise":
            user.user_type = "enterprise"

        # 2. 同步工商数据
        sync_info: dict[str, Any] = {"synced": False, "fields": {}, "suggestions": []}
        try:
            synced_data = await self.sync_service.sync(name=name, credit_code=credit_code)
            sync_info["synced"] = True
            sync_info["fields"] = synced_data
        except EnterpriseNotFoundError as e:
            logger.warning("工商同步失败: %s", e)
            sync_info["suggestions"].append("工商数据库未找到，请检查企业名称或信用代码")
            synced_data = {"name": name, "credit_code": credit_code}

        # 3. 创建 Enterprise 记录
        ent_id = gen_enterprise_id()
        enterprise = Enterprise(
            enterprise_id=ent_id,
            user_id=user_id,
            credit_code=synced_data.get("credit_code") or credit_code,
            name=synced_data.get("name") or name or "未命名企业",
            legal_rep=synced_data.get("legal_rep"),
            reg_capital=synced_data.get("reg_capital"),
            establish_date=synced_data.get("establish_date"),
            operating_years=synced_data.get("operating_years"),
            reg_address=synced_data.get("reg_address"),
            industry_code=synced_data.get("industry_code"),
            industry_name=synced_data.get("industry_name"),
            industry_tags=synced_data.get("industry_tags"),
            enterprise_status=synced_data.get("enterprise_status"),
            business_scope_detail=synced_data.get("business_scope_detail"),
            last_synced_at=synced_data.get("last_synced_at"),
            data_source=synced_data.get("data_source") or "manual",
        )
        self.db.add(enterprise)

        # 4. 计算完整度
        completeness = completeness_calculator.calculate("enterprise", enterprise.__dict__)
        user.profile_completeness = completeness

        # 5. 向量化
        try:
            summary = self.vectorizer._build_enterprise_summary(enterprise)
            vec_id = await self.vectorizer.vectorize_enterprise(enterprise, ent_id)
            enterprise.summary_text = summary
            enterprise.vector_id = vec_id
        except Exception as e:
            logger.warning("企业向量化失败: %s", e)

        # 6. 生成建议
        details = completeness_calculator.get_dimension_details("enterprise", enterprise.__dict__)
        for d in details:
            if d["score"] < d["weight"] and d["missing_fields"]:
                sync_info["suggestions"].append(
                    f"补充「{d['label']}」可提升匹配精度（+{d['weight'] - d['score']}分）"
                )

        await self.db.flush()
        return enterprise, sync_info

    async def update_enterprise(
        self,
        enterprise_id: str,
        updates: dict[str, Any],
    ) -> tuple[Enterprise, dict]:
        """更新企业补充信息"""
        enterprise = await self.get_enterprise(enterprise_id)

        for key, value in updates.items():
            if value is not None and hasattr(enterprise, key):
                setattr(enterprise, key, value)

        # 重算完整度
        user = await self.get_user(enterprise.user_id)
        completeness = completeness_calculator.calculate("enterprise", enterprise.__dict__)
        user.profile_completeness = completeness

        # 重新向量化
        try:
            summary = self.vectorizer._build_enterprise_summary(enterprise)
            vec_id = await self.vectorizer.vectorize_enterprise(enterprise, enterprise_id)
            enterprise.summary_text = summary
            enterprise.vector_id = vec_id
        except Exception as e:
            logger.warning("企业重新向量化失败: %s", e)

        await self.db.flush()

        result_info = {
            "completeness": completeness,
            "dimensions": completeness_calculator.get_dimension_details(
                "enterprise", enterprise.__dict__
            ),
        }
        return enterprise, result_info

    async def get_enterprise(self, enterprise_id: str) -> Enterprise:
        result = await self.db.get(Enterprise, enterprise_id)
        if not result:
            raise NotFoundError("Enterprise", enterprise_id)
        return result

    async def get_enterprise_by_user(self, user_id: str) -> Optional[Enterprise]:
        stmt = select(Enterprise).where(Enterprise.user_id == user_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    # ---- 个人 ----
    async def create_individual(
        self,
        user_id: Optional[str] = None,
        profile_data: Optional[dict] = None,
    ) -> tuple[Individual, dict]:
        """创建个人档案"""
        profile_data = profile_data or {}

        if user_id:
            user = await self.get_user(user_id)
        else:
            user = await self.create_user(
                name=profile_data.get("name"),
                user_type="individual",
            )
            user_id = user.id

        if user.user_type != "individual":
            user.user_type = "individual"

        ind_id = gen_individual_id()
        individual = Individual(
            individual_id=ind_id,
            user_id=user_id,
            **{k: v for k, v in profile_data.items() if hasattr(Individual, k)},
        )
        self.db.add(individual)

        # 完整度
        completeness = completeness_calculator.calculate("individual", individual.__dict__)
        user.profile_completeness = completeness

        # 向量化
        try:
            summary = self.vectorizer._build_individual_summary(individual)
            vec_id = await self.vectorizer.vectorize_individual(individual, ind_id)
            individual.summary_text = summary
            individual.vector_id = vec_id
        except Exception as e:
            logger.warning("个人向量化失败: %s", e)

        await self.db.flush()

        info = {
            "completeness": completeness,
            "suggestions": [],
        }
        details = completeness_calculator.get_dimension_details("individual", individual.__dict__)
        for d in details:
            if d["score"] < d["weight"] and d["missing_fields"]:
                info["suggestions"].append(
                    f"补充「{d['label']}」可提升匹配精度（+{d['weight'] - d['score']}分）"
                )

        return individual, info

    async def update_individual(
        self,
        individual_id: str,
        updates: dict[str, Any],
    ) -> tuple[Individual, dict]:
        """更新个人档案"""
        individual = await self.get_individual(individual_id)

        for key, value in updates.items():
            if value is not None and hasattr(individual, key):
                setattr(individual, key, value)

        # 重算完整度
        user = await self.get_user(individual.user_id)
        completeness = completeness_calculator.calculate("individual", individual.__dict__)
        user.profile_completeness = completeness

        # 重新向量化
        try:
            summary = self.vectorizer._build_individual_summary(individual)
            vec_id = await self.vectorizer.vectorize_individual(individual, individual_id)
            individual.summary_text = summary
            individual.vector_id = vec_id
        except Exception as e:
            logger.warning("个人重新向量化失败: %s", e)

        await self.db.flush()

        result_info = {
            "completeness": completeness,
            "dimensions": completeness_calculator.get_dimension_details(
                "individual", individual.__dict__
            ),
        }
        return individual, result_info

    async def get_individual(self, individual_id: str) -> Individual:
        result = await self.db.get(Individual, individual_id)
        if not result:
            raise NotFoundError("Individual", individual_id)
        return result

    async def get_individual_by_user(self, user_id: str) -> Optional[Individual]:
        stmt = select(Individual).where(Individual.user_id == user_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    # ---- 完整度 ----
    async def get_completeness(self, user_id: str) -> dict:
        """获取画像完整度"""
        user = await self.get_user(user_id)

        if user.user_type == "enterprise":
            ent = await self.get_enterprise_by_user(user_id)
            if not ent:
                raise NotFoundError("Enterprise", f"user={user_id}")
            details = completeness_calculator.get_dimension_details("enterprise", ent.__dict__)
            total = completeness_calculator.calculate("enterprise", ent.__dict__)
            profile_type = "enterprise"
        else:
            ind = await self.get_individual_by_user(user_id)
            if not ind:
                raise NotFoundError("Individual", f"user={user_id}")
            details = completeness_calculator.get_dimension_details("individual", ind.__dict__)
            total = completeness_calculator.calculate("individual", ind.__dict__)
            profile_type = "individual"

        return {
            "profile_type": profile_type,
            "total_score": total,
            "max_score": 100,
            "dimensions": details,
        }
