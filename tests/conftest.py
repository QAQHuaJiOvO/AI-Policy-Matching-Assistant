"""pytest 公共夹具

测试环境统一走 mock 后端 + 内存向量 + in-memory sqlite(StaticPool)，
与生产栈解耦，无需 docker / API Key / Redis。

注意：env 必须在 import app.* 之前设置（settings 在 import app.config 时固化）。
"""

from __future__ import annotations

import os

# ---- 必须先于任何 app 导入 ----
os.environ.setdefault("LLM_BACKEND", "mock")
os.environ.setdefault("EMBEDDING_BACKEND", "mock")
os.environ.setdefault("VECTOR_STORE_BACKEND", "in_memory")
os.environ.setdefault("CACHE_BACKEND", "memory")
os.environ.setdefault("SCHEDULER_ENABLED", "false")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from datetime import date  # noqa: E402

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.models.enterprise import Enterprise  # noqa: E402
from app.models.individual import Individual  # noqa: E402
from app.models.policy import Policy  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services.profile.profile_vectorizer import ProfileVectorizer  # noqa: E402
from app.utils.id_gen import (  # noqa: E402
    gen_enterprise_id,
    gen_individual_id,
    gen_policy_id,
    gen_user_id,
)


# ============================================================
# 单例重置（每个测试前后）
# ============================================================
@pytest.fixture(autouse=True)
def reset_singletons():
    """每个测试前后重置 LLM / Embedding / VectorStore / 历史存储单例"""
    from app.core import embedding_client as emb_mod
    from app.core import enterprise_data_service as ent_mod
    from app.core import llm_client as llm_mod
    from app.core import vector_store as vs_mod
    from app.agent.memory import reset_chat_history_store

    def _reset():
        vs_mod.reset_vector_store()
        llm_mod.reset_llm_client()
        emb_mod.reset_embedding_client()
        ent_mod.reset_enterprise_data_service()
        reset_chat_history_store()

    _reset()
    yield
    _reset()


# ============================================================
# 数据库引擎（in-memory sqlite + StaticPool 单连接共享）
# ============================================================
@pytest_asyncio.fixture
async def db_engine():
    from app.models import Base  # noqa: F401（确保所有模型注册）
    from app.models import (  # noqa: F401
        enterprise,
        individual,
        match_result,
        notification,
        policy,
        user,
    )

    engine = create_async_engine(
        "sqlite+aiosqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


class SeedData:
    """种子数据句柄"""

    def __init__(self, engine, sessionmaker_):
        self.engine = engine
        self.sessionmaker = sessionmaker_
        self.individual_user_id: str = ""
        self.individual_id: str = ""
        self.enterprise_user_id: str = ""
        self.enterprise_id: str = ""
        self.policy_ids: list[str] = []


# ============================================================
# 种子数据
# ============================================================
def _make_individual_policy(pid: str) -> Policy:
    return Policy(
        policy_id=pid,
        title="福州市高校毕业生就业补贴",
        doc_number="榕人社〔2024〕21号",
        department="福州市人社局",
        publish_date=date(2024, 4, 1),
        effective_date=date(2024, 5, 1),
        expiry_date=date(2027, 12, 31),
        level="市级",
        region_code="3501",
        region_name="福建省福州市",
        target_audience="individual",
        policy_types=["资金补贴"],
        tags=["高校毕业生", "就业补贴", "福州"],
        content_text="对到福州就业的应届高校毕业生给予一次性就业补贴...",
        status="active",
        parse_result={
            "policy_type": ["资金补贴"],
            "target_audience": "individual",
            "region_scope": {
                "provinces": ["35"],
                "cities": ["3501"],
                "scope_type": "福州市",
            },
            "personal_requirements": {
                "education_min": "本科",
                "age_min": 18,
                "age_max": 45,
                "employment_status": ["employed"],
            },
            "support_content": {
                "type": "资金补贴",
                "amount": {"type": "one_time", "max_value": 10000},
                "description": "一次性就业补贴，最高1万元",
            },
            "application_info": {
                "application_deadline": "2027-12-31",
                "accepting_department": "福州市人社局",
                "application_method": "线上申报",
            },
        },
    )


def _make_enterprise_policy(pid: str) -> Policy:
    return Policy(
        policy_id=pid,
        title="福建省高新技术企业培育扶持办法",
        doc_number="闽科高〔2024〕12号",
        department="福建省科技厅",
        publish_date=date(2024, 3, 15),
        effective_date=date(2024, 4, 1),
        expiry_date=date(2027, 3, 31),
        level="省级",
        region_code="35",
        region_name="福建省",
        target_audience="enterprise",
        policy_types=["资金补贴", "资质认定"],
        tags=["高新技术企业", "研发补贴"],
        content_text="对首次认定为国家高新技术企业的给予一次性奖励...",
        status="active",
        parse_result={
            "policy_type": ["资金补贴", "资质认定"],
            "target_audience": "enterprise",
            "industry_scope": {
                "included": ["制造业", "高新技术", "新能源", "信息技术"],
                "excluded": [],
            },
            "region_scope": {
                "provinces": ["35"],
                "cities": [],
                "scope_type": "全省",
            },
            "enterprise_requirements": {
                "qualification_requirements": ["高新技术企业"],
                "establishment_years_min": 1,
            },
            "support_content": {
                "type": "资金补贴",
                "amount": {"type": "max", "max_value": 5000000},
                "description": "按研发投入比例补贴，最高500万元",
            },
        },
    )


async def _seed(session: AsyncSession) -> SeedData:
    """写入 2 政策 + 1 个人用户 + 1 企业用户，并向量化政策"""
    pid_ind = gen_policy_id()
    pid_ent = gen_policy_id()
    pol_ind = _make_individual_policy(pid_ind)
    pol_ent = _make_enterprise_policy(pid_ent)
    session.add_all([pol_ind, pol_ent])

    # 个人用户（福州/本科/employed/24岁/应届 → 命中就业补贴）
    ind_uid = gen_user_id()
    ind_id = gen_individual_id()
    ind_user = User(
        id=ind_uid, name="测试个人", user_type="individual", profile_completeness=80
    )
    individual = Individual(
        individual_id=ind_id,
        user_id=ind_uid,
        name="测试个人",
        gender="男",
        age=24,
        hukou_region_code="3501",
        current_region_code="3501",
        current_region_name="福州市",
        education="本科",
        graduation_year=2024,
        employment_status="employed",
        employer_name="测试公司",
        monthly_income=4000,
        social_security_years=1,
        housing_type="rent",
        marital_status="未婚",
        has_children=False,
    )
    session.add_all([ind_user, individual])

    # 企业用户（新能源/高新技术企业/宁德 → 命中高企办法）
    ent_uid = gen_user_id()
    ent_id = gen_enterprise_id()
    ent_user = User(
        id=ent_uid, name="测试科技有限公司", user_type="enterprise", profile_completeness=75
    )
    enterprise = Enterprise(
        enterprise_id=ent_id,
        user_id=ent_uid,
        name="测试科技有限公司",
        credit_code="91350900TEST00001X",
        industry_code="C3841",
        industry_name="新能源",
        industry_tags=["锂电池", "动力电池"],
        qualifications=["高新技术企业"],
        reg_address="福建省宁德市蕉城区",
        scale_level="大型",
        revenue_estimate="10亿-100亿",
        employee_count=500,
    )
    session.add_all([ent_user, enterprise])

    await session.flush()

    # 向量化政策（供 RAG 检索 + 匹配向量召回）
    from app.core.embedding_client import get_embedding_client
    from app.core.vector_store import get_vector_store

    vectorizer = ProfileVectorizer(get_embedding_client(), get_vector_store())
    await vectorize_policy_safe(vectorizer, pol_ind, pid_ind)
    await vectorize_policy_safe(vectorizer, pol_ent, pid_ent)

    await session.commit()

    sd = SeedData(None, None)
    sd.individual_user_id = ind_uid
    sd.individual_id = ind_id
    sd.enterprise_user_id = ent_uid
    sd.enterprise_id = ent_id
    sd.policy_ids = [pid_ind, pid_ent]
    return sd


async def vectorize_policy_safe(vectorizer, pol, pid):
    """容错向量化（embedding/store 异常不应阻断 seed）"""
    try:
        await vectorizer.vectorize_policy(pol, pid)
    except Exception as exc:  # pragma: no cover - 诊断用
        import logging

        logging.getLogger(__name__).warning("seed 向量化失败: %s", exc)


@pytest_asyncio.fixture
async def seeded(db_engine):
    """种子数据库 + 句柄"""
    factory = async_sessionmaker(
        db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    async with factory() as session:
        sd = await _seed(session)
    sd.engine = db_engine
    sd.sessionmaker = factory
    yield sd


@pytest.fixture
def agent_deps_factory():
    """返回构造 AgentDeps 的工厂（注入 mock 单例）"""

    def _make(session: AsyncSession):
        from app.agent.graph import AgentDeps
        from app.core.embedding_client import get_embedding_client
        from app.core.enterprise_data_service import get_enterprise_data_service
        from app.core.llm_client import get_llm_client
        from app.core.vector_store import get_vector_store
        from app.services.profile.profile_service import ProfileService

        embedding = get_embedding_client()
        store = get_vector_store()
        return AgentDeps(
            db=session,
            llm=get_llm_client(),
            embedding=embedding,
            store=store,
            profile_service=ProfileService(
                session, get_enterprise_data_service(), embedding, store
            ),
        )

    return _make
