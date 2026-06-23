"""画像向量化服务

将企业/个人/政策画像转为文本摘要，再通过 Embedding 生成向量，存入 VectorStore。
对应文档 6.1 Step3 / 6.2 Step3 / 5.4 Step4。
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from app.core.embedding_client import EmbeddingClient
from app.core.vector_store import VectorStore
from app.utils.id_gen import gen_vector_id

logger = logging.getLogger(__name__)

# 集合名常量
COLLECTION_POLICY = "policy_vectors"
COLLECTION_ENTERPRISE = "enterprise_vectors"
COLLECTION_INDIVIDUAL = "individual_vectors"


class ProfileVectorizer:
    """画像向量化器"""

    def __init__(
        self,
        embedding_client: EmbeddingClient,
        vector_store: VectorStore,
    ):
        self.embedding = embedding_client
        self.store = vector_store

    # ---- 摘要构建 ----
    @staticmethod
    def _build_enterprise_summary(ent: Any) -> str:
        """构建企业画像摘要文本"""
        parts = []

        name = _get(ent, "name")
        if name:
            parts.append(f"企业：{name}")

        reg_addr = _get(ent, "reg_address")
        if reg_addr:
            parts.append(f"地址：{reg_addr}")

        industry = _get(ent, "industry_name")
        if industry:
            parts.append(f"行业：{industry}")

        tags = _get(ent, "industry_tags")
        if tags:
            parts.append(f"标签：{'、'.join(tags)}")

        quals = _get(ent, "qualifications")
        if quals:
            parts.append(f"资质：{'、'.join(quals)}")

        revenue = _get(ent, "revenue_estimate")
        if revenue:
            parts.append(f"营收：{revenue}")

        scale = _get(ent, "scale_level")
        if scale:
            parts.append(f"规模：{scale}")

        emp = _get(ent, "employee_count")
        if emp:
            parts.append(f"员工：{emp}人")

        rd = _get(ent, "rd_ratio")
        if rd:
            parts.append(f"研发占比：{rd}")

        patents = _get(ent, "invention_patents")
        if patents:
            parts.append(f"发明专利：{patents}项")

        scope = _get(ent, "business_scope_detail")
        if scope:
            parts.append(f"经营范围：{scope[:100]}")

        return "；".join(parts)

    @staticmethod
    def _build_individual_summary(ind: Any) -> str:
        """构建个人画像摘要文本"""
        parts = []

        name = _get(ind, "name")
        if name:
            parts.append(f"姓名：{name}")

        age = _get(ind, "age")
        if age:
            parts.append(f"{age}岁")

        gender = _get(ind, "gender")
        if gender:
            parts.append(gender)

        region = _get(ind, "current_region_name") or _get(ind, "current_region_code")
        if region:
            parts.append(f"居住地：{region}")

        edu = _get(ind, "education")
        if edu:
            parts.append(f"学历：{edu}")

        major = _get(ind, "major")
        if major:
            parts.append(f"专业：{major}")

        emp_status = _get(ind, "employment_status")
        if emp_status:
            status_map = {
                "employed": "在职",
                "unemployed": "失业",
                "self_employed": "自由职业",
                "student": "学生",
                "retired": "退休",
            }
            parts.append(f"就业：{status_map.get(emp_status, emp_status)}")

        occupation = _get(ind, "occupation")
        if occupation:
            parts.append(f"职业：{occupation}")

        income = _get(ind, "monthly_income")
        if income:
            parts.append(f"月收入：{income}元")

        housing = _get(ind, "housing_type")
        if housing:
            housing_map = {"own": "自有住房", "rent": "租房", "other": "其他"}
            parts.append(f"住房：{housing_map.get(housing, housing)}")

        special = _get(ind, "special_identities")
        if special:
            parts.append(f"特殊身份：{'、'.join(special)}")

        return "；".join(parts)

    @staticmethod
    def _build_policy_summary(pol: Any) -> str:
        """从 parse_result 提取关键条件，构建政策摘要"""
        parts = []

        title = _get(pol, "title")
        if title:
            parts.append(f"政策：{title}")

        parse = _get(pol, "parse_result") or {}
        if not parse and isinstance(pol, dict):
            parse = pol

        # 政策类型
        ptype = parse.get("policy_type")
        if ptype:
            if isinstance(ptype, list):
                parts.append(f"类型：{'、'.join(ptype)}")
            else:
                parts.append(f"类型：{ptype}")

        # 目标受众
        audience = parse.get("target_audience")
        if audience:
            parts.append(f"面向：{'企业' if audience == 'enterprise' else '个人'}")

        # 行业范围
        industry_scope = parse.get("industry_scope") or {}
        included = industry_scope.get("included") or []
        if included:
            parts.append(f"适用行业：{'、'.join(included)}")

        # 地域
        region_scope = parse.get("region_scope") or {}
        scope_type = region_scope.get("scope_type")
        if scope_type:
            provinces = region_scope.get("provinces") or []
            cities = region_scope.get("cities") or []
            locs = provinces + cities
            if locs:
                parts.append(f"地域：{scope_type}（{'、'.join(locs)}）")
            else:
                parts.append(f"地域：{scope_type}")

        # 适用条件
        ent_req = parse.get("enterprise_requirements") or {}
        if ent_req:
            quals = ent_req.get("qualification_requirements") or []
            if quals:
                parts.append(f"资质要求：{'、'.join(quals)}")
            years = ent_req.get("establishment_years_min")
            if years:
                parts.append(f"成立年限：≥{years}年")
            scale = ent_req.get("scale_requirements") or {}
            if scale:
                rev = scale.get("revenue_min")
                if rev:
                    parts.append(f"营收要求：≥{rev}")

        pers_req = parse.get("personal_requirements") or {}
        if pers_req:
            edu = pers_req.get("education_min")
            if edu:
                parts.append(f"学历要求：{edu}")
            age_min = pers_req.get("age_min")
            age_max = pers_req.get("age_max")
            if age_min or age_max:
                parts.append(f"年龄：{age_min or ''}-{age_max or ''}岁")
            emp = pers_req.get("employment_status")
            if emp:
                parts.append(f"就业状态：{'、'.join(emp) if isinstance(emp, list) else emp}")
            special = pers_req.get("special_identity")
            if special:
                parts.append(f"特殊身份：{'、'.join(special)}")

        # 支持内容
        support = parse.get("support_content") or {}
        if support:
            stype = support.get("type")
            amount = support.get("amount") or {}
            desc = support.get("description") or ""
            if stype:
                parts.append(f"支持类型：{stype}")
            if desc:
                parts.append(f"支持内容：{desc}")
            if isinstance(amount, dict):
                max_val = amount.get("max_value")
                monthly = amount.get("value")
                if max_val:
                    parts.append(f"最高 {max_val} 元")
                if monthly:
                    parts.append(f"每月 {monthly} 元")

        return "；".join(parts)

    # ---- 向量化 ----
    async def vectorize_enterprise(self, ent: Any, ent_id: str) -> str:
        """向量化企业画像，返回 vector_id"""
        summary = self._build_enterprise_summary(ent)
        vec = await self.embedding.embed(summary)

        vec_id = _get(ent, "vector_id") or gen_vector_id("enterprise")
        await self.store.upsert(
            collection=COLLECTION_ENTERPRISE,
            id=vec_id,
            vector=vec,
            metadata={
                "enterprise_id": ent_id,
                "name": _get(ent, "name") or "",
                "industry_code": _get(ent, "industry_code") or "",
                "region_code": _extract_region_from_address(_get(ent, "reg_address")),
            },
        )
        logger.info("企业向量已更新: %s (id=%s)", _get(ent, "name"), vec_id)
        return vec_id

    async def vectorize_individual(self, ind: Any, ind_id: str) -> str:
        """向量化个人画像"""
        summary = self._build_individual_summary(ind)
        vec = await self.embedding.embed(summary)

        vec_id = _get(ind, "vector_id") or gen_vector_id("individual")
        await self.store.upsert(
            collection=COLLECTION_INDIVIDUAL,
            id=vec_id,
            vector=vec,
            metadata={
                "individual_id": ind_id,
                "name": _get(ind, "name") or "",
                "region_code": _get(ind, "current_region_code") or "",
                "employment_status": _get(ind, "employment_status") or "",
                "education": _get(ind, "education") or "",
            },
        )
        logger.info("个人向量已更新: %s (id=%s)", _get(ind, "name"), vec_id)
        return vec_id

    async def vectorize_policy(self, pol: Any, pol_id: str) -> str:
        """向量化政策"""
        summary = self._build_policy_summary(pol)
        vec = await self.embedding.embed(summary)

        vec_id = _get(pol, "vector_id") or gen_vector_id("policy")
        await self.store.upsert(
            collection=COLLECTION_POLICY,
            id=vec_id,
            vector=vec,
            metadata={
                "policy_id": pol_id,
                "title": _get(pol, "title") or "",
                "target_audience": _get(pol, "target_audience")
                or (_get(pol, "parse_result") or {}).get("target_audience", ""),
                "level": _get(pol, "level") or "",
                "region_code": _get(pol, "region_code") or "",
                "status": _get(pol, "status") or "active",
            },
        )
        logger.info("政策向量已更新: %s (id=%s)", _get(pol, "title"), vec_id)
        return vec_id

    async def vectorize_profile_dict(
        self,
        profile_type: str,
        data: dict,
        entity_id: str,
    ) -> tuple[str, str]:
        """向量化字典形式的画像（用于实时匹配，无需先存 ORM）

        Returns:
            (summary_text, vector_id) - vector_id 为临时值
        """
        if profile_type == "enterprise":
            summary = self._build_enterprise_summary(data)
        else:
            summary = self._build_individual_summary(data)

        vec = await self.embedding.embed(summary)
        vec_id = f"temp_{entity_id}"

        collection = (
            COLLECTION_ENTERPRISE if profile_type == "enterprise" else COLLECTION_INDIVIDUAL
        )
        await self.store.upsert(
            collection=collection,
            id=vec_id,
            vector=vec,
            metadata={"entity_id": entity_id, "temp": True},
        )
        return summary, vec_id


# ---- 工具函数 ----
def _get(obj: Any, key: str, default: Any = None) -> Any:
    """从 ORM 对象或 dict 中取值"""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _extract_region_from_address(address: Optional[str]) -> str:
    """从地址中提取地域码（精简版）"""
    if not address:
        return ""
    # 简单映射
    region_map = {
        "福建": "35",
        "福州": "3501",
        "厦门": "3502",
        "宁德": "3509",
        "泉州": "3505",
        "广东": "44",
        "深圳": "4403",
    }
    for keyword, code in region_map.items():
        if keyword in address:
            return code
    return ""
