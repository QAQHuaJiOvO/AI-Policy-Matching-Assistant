"""种子数据初始化

预填 8-10 条政策的 parse_result JSONB（手工编写，对应文档第五章 schema）。
同时 seed 一家示例企业（宁德时代）和两个示例个人（张三、李四）。
写入后立即调用 ProfileVectorizer.vectorize_policy 把政策向量化。

对应文档验证步骤: python scripts/seed_data.py
"""

from __future__ import annotations

import asyncio
import sys
from datetime import date
from pathlib import Path

# Windows 控制台 UTF-8 支持
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.database import async_session_factory, engine, init_db
from app.core.embedding_client import get_embedding_client
from app.core.enterprise_data_service import get_enterprise_data_service
from app.core.vector_store import get_vector_store
from app.models.enterprise import Enterprise
from app.models.individual import Individual
from app.models.policy import Policy
from app.models.user import User
from app.services.profile.profile_vectorizer import ProfileVectorizer
from app.utils.id_gen import gen_enterprise_id, gen_individual_id, gen_policy_id, gen_user_id


# ============================================================
# 种子政策数据（10 条，5 企业 + 5 个人）
# parse_result 严格按文档第五章 schema 编写
# ============================================================

SEED_POLICIES = [
    # ==================== 企业政策（5 条） ====================
    {
        "policy_id": None,  # 运行时生成
        "title": "福建省高新技术企业培育扶持办法",
        "doc_number": "闽科高〔2024〕12号",
        "department": "福建省科技厅",
        "publish_date": date(2024, 3, 15),
        "effective_date": date(2024, 4, 1),
        "expiry_date": date(2027, 3, 31),
        "level": "省级",
        "region_code": "35",
        "region_name": "福建省",
        "target_audience": "enterprise",
        "policy_types": ["资金补贴", "资质认定"],
        "tags": ["高新技术企业", "研发补贴"],
        "content_text": "为培育高新技术企业，对首次认定为国家高新技术企业的，给予一次性奖励...",
        "parse_result": {
            "policy_type": ["资金补贴", "资质认定"],
            "target_audience": "enterprise",
            "industry_scope": {
                "included": ["制造业", "高新技术", "新能源", "信息技术", "生物医药"],
                "excluded": ["房地产", "金融"],
                "description": "面向高新技术企业所在的重点支持产业",
            },
            "region_scope": {
                "provinces": ["35"],
                "cities": [],
                "scope_type": "全省",
            },
            "enterprise_requirements": {
                "registration_requirement": "在福建省内注册",
                "scale_requirements": {"revenue_min": 20000000},
                "qualification_requirements": ["高新技术企业"],
                "establishment_years_min": 1,
                "ip_requirements": {"invention_patent_min": 1},
                "other_requirements": ["研发投入占营收比≥3%"],
            },
            "support_content": {
                "type": "资金补贴",
                "amount": {
                    "type": "max",
                    "max_value": 5000000,
                    "description": "按研发投入比例补贴",
                },
                "duration": "一次性",
            },
            "application_info": {
                "application_deadline": "2027-03-31",
                "accepting_department": "省科技厅",
                "application_method": "线上申报",
            },
        },
    },
    {
        "policy_id": None,
        "title": "宁德市新能源产业发展专项资金",
        "doc_number": "宁政〔2024〕35号",
        "department": "宁德市工信局",
        "publish_date": date(2024, 5, 20),
        "effective_date": date(2024, 6, 1),
        "expiry_date": date(2026, 12, 31),
        "level": "市级",
        "region_code": "3509",
        "region_name": "福建省宁德市",
        "target_audience": "enterprise",
        "policy_types": ["资金补贴"],
        "tags": ["新能源", "锂电池", "动力电池", "储能"],
        "content_text": "支持新能源产业发展，对锂离子电池、动力电池、储能系统等企业给予专项资金支持...",
        "parse_result": {
            "policy_type": ["资金补贴"],
            "target_audience": "enterprise",
            "industry_scope": {
                "included": ["锂离子电池", "动力电池", "新能源", "储能", "C3841"],
                "excluded": [],
                "description": "新能源相关产业链",
            },
            "region_scope": {
                "provinces": ["35"],
                "cities": ["3509"],
                "scope_type": "全市",
            },
            "enterprise_requirements": {
                "registration_requirement": "在宁德市注册",
                "scale_requirements": {"revenue_min": 50000000, "employee_min": 50},
                "qualification_requirements": [],
                "establishment_years_min": 2,
                "ip_requirements": {},
                "other_requirements": ["主营业务为新能源相关"],
            },
            "support_content": {
                "type": "资金补贴",
                "amount": {
                    "type": "max",
                    "max_value": 3000000,
                    "description": "按项目投资额比例补贴",
                },
                "duration": "一次性",
            },
            "application_info": {
                "application_deadline": "2026-12-31",
                "accepting_department": "宁德市工信局",
                "application_method": "线上+线下",
            },
        },
    },
    {
        "policy_id": None,
        "title": "科技型中小企业评价办法",
        "doc_number": "国科发政〔2024〕18号",
        "department": "科技部",
        "publish_date": date(2024, 1, 10),
        "effective_date": date(2024, 2, 1),
        "expiry_date": None,
        "level": "国家级",
        "region_code": "",
        "region_name": "全国",
        "target_audience": "enterprise",
        "policy_types": ["资质认定"],
        "tags": ["科技型中小企业", "创新"],
        "content_text": "科技型中小企业评价入库，享受研发费用加计扣除等优惠政策...",
        "parse_result": {
            "policy_type": ["资质认定"],
            "target_audience": "enterprise",
            "industry_scope": {
                "included": ["科技", "研发", "软件", "信息技术", "制造"],
                "excluded": [],
                "description": "面向科技型中小企业",
            },
            "region_scope": {
                "provinces": [],
                "cities": [],
                "scope_type": "全国",
            },
            "enterprise_requirements": {
                "registration_requirement": "在中国境内注册",
                "scale_requirements": {"employee_min": 5},
                "qualification_requirements": [],
                "establishment_years_min": 1,
                "ip_requirements": {},
                "other_requirements": [
                    "科技人员占职工总数≥10%",
                    "研发费用占比≥3%",
                ],
            },
            "support_content": {
                "type": "资质认定",
                "amount": {
                    "type": "tax_deduction",
                    "description": "研发费用加计扣除100%",
                },
                "duration": "长期",
            },
            "application_info": {
                "application_deadline": None,
                "accepting_department": "省级科技管理部门",
                "application_method": "线上平台",
            },
        },
    },
    {
        "policy_id": None,
        "title": "专精特新小巨人企业奖补政策",
        "doc_number": "工信厅企业〔2024〕26号",
        "department": "工信部",
        "publish_date": date(2024, 4, 8),
        "effective_date": date(2024, 5, 1),
        "expiry_date": date(2027, 4, 30),
        "level": "国家级",
        "region_code": "",
        "region_name": "全国",
        "target_audience": "enterprise",
        "policy_types": ["资金补贴", "资质认定"],
        "tags": ["专精特新", "小巨人", "制造业"],
        "content_text": "对获得国家级专精特新小巨人认定的企业给予奖补...",
        "parse_result": {
            "policy_type": ["资金补贴", "资质认定"],
            "target_audience": "enterprise",
            "industry_scope": {
                "included": ["制造业", "专精特新"],
                "excluded": ["房地产", "金融"],
                "description": "面向专业化、精细化、特色化、新颖化企业",
            },
            "region_scope": {
                "provinces": [],
                "cities": [],
                "scope_type": "全国",
            },
            "enterprise_requirements": {
                "registration_requirement": "在中国境内注册",
                "scale_requirements": {"revenue_min": 100000000},
                "qualification_requirements": ["专精特新小巨人"],
                "establishment_years_min": 3,
                "ip_requirements": {"invention_patent_min": 2},
                "other_requirements": ["主营业务收入占比≥70%"],
            },
            "support_content": {
                "type": "资金补贴",
                "amount": {
                    "type": "max",
                    "max_value": 600000,
                    "description": "一次性奖补",
                },
                "duration": "一次性",
            },
            "application_info": {
                "application_deadline": "2027-04-30",
                "accepting_department": "工信部",
                "application_method": "线上申报",
            },
        },
    },
    {
        "policy_id": None,
        "title": "企业研发费用加计扣除政策",
        "doc_number": "财税〔2024〕7号",
        "department": "财政部、税务总局",
        "publish_date": date(2024, 2, 28),
        "effective_date": date(2024, 1, 1),
        "expiry_date": None,
        "level": "国家级",
        "region_code": "",
        "region_name": "全国",
        "target_audience": "enterprise",
        "policy_types": ["税收优惠"],
        "tags": ["研发费用", "加计扣除", "税收优惠"],
        "content_text": "企业开展研发活动的，研发费用按100%加计扣除...",
        "parse_result": {
            "policy_type": ["税收优惠"],
            "target_audience": "enterprise",
            "industry_scope": {
                "included": [],
                "excluded": ["烟草", "住宿餐饮"],
                "description": "除负面清单行业外均可享受",
            },
            "region_scope": {
                "provinces": [],
                "cities": [],
                "scope_type": "全国",
            },
            "enterprise_requirements": {
                "registration_requirement": "在中国境内注册的居民企业",
                "scale_requirements": {},
                "qualification_requirements": [],
                "establishment_years_min": 1,
                "ip_requirements": {},
                "other_requirements": ["有实际研发活动支出"],
            },
            "support_content": {
                "type": "税收优惠",
                "amount": {
                    "type": "tax_deduction",
                    "description": "研发费用按100%加计扣除",
                },
                "duration": "长期有效",
            },
            "application_info": {
                "application_deadline": None,
                "accepting_department": "主管税务机关",
                "application_method": "企业所得税预缴时申报",
            },
        },
    },
    # ==================== 个人政策（5 条） ====================
    {
        "policy_id": None,
        "title": "福州市高校毕业生就业补贴",
        "doc_number": "榕人社〔2024〕19号",
        "department": "福州市人社局",
        "publish_date": date(2024, 3, 1),
        "effective_date": date(2024, 4, 1),
        "expiry_date": None,
        "level": "市级",
        "region_code": "3501",
        "region_name": "福建省福州市",
        "target_audience": "individual",
        "policy_types": ["就业扶持"],
        "tags": ["高校毕业生", "就业补贴", "应届"],
        "content_text": "对在福州就业的高校毕业生给予一次性就业补贴...",
        "parse_result": {
            "policy_type": ["就业扶持"],
            "target_audience": "individual",
            "region_scope": {
                "provinces": ["35"],
                "cities": ["3501"],
                "scope_type": "全市",
            },
            "personal_requirements": {
                "age_min": None,
                "age_max": None,
                "education_min": "本科",
                "employment_status": ["employed"],
                "hukou_requirement": None,
                "income_max": None,
                "social_security_years_min": None,
                "housing_requirement": None,
                "special_identity": ["应届毕业生"],
                "marital_status": None,
                "dependents_requirement": None,
            },
            "support_content": {
                "type": "就业补贴",
                "amount": {
                    "type": "one_time",
                    "max_value": 15000,
                    "description": "一次性就业补贴，最高1.5万元",
                },
                "duration": "一次性",
            },
            "application_info": {
                "application_deadline": None,
                "accepting_department": "福州市人社局",
                "application_method": "线上申报",
                "required_materials": ["身份证", "学历证明", "劳动合同", "社保缴纳证明"],
            },
        },
    },
    {
        "policy_id": None,
        "title": "福建省新就业人员租房补贴",
        "doc_number": "闽住建〔2024〕8号",
        "department": "福建省住建厅",
        "publish_date": date(2024, 4, 12),
        "effective_date": date(2024, 5, 1),
        "expiry_date": None,
        "level": "省级",
        "region_code": "35",
        "region_name": "福建省",
        "target_audience": "individual",
        "policy_types": ["住房保障"],
        "tags": ["租房补贴", "新就业", "住房"],
        "content_text": "对新就业无房人员给予租房补贴...",
        "parse_result": {
            "policy_type": ["住房保障"],
            "target_audience": "individual",
            "region_scope": {
                "provinces": ["35"],
                "cities": [],
                "scope_type": "全省",
            },
            "personal_requirements": {
                "age_min": 18,
                "age_max": 45,
                "education_min": "大专",
                "employment_status": ["employed"],
                "hukou_requirement": None,
                "income_max": 60000,
                "social_security_years_min": None,
                "housing_requirement": "无自有住房",
                "special_identity": [],
                "marital_status": None,
                "dependents_requirement": None,
            },
            "support_content": {
                "type": "租房补贴",
                "amount": {
                    "type": "monthly",
                    "value": 1500,
                    "description": "每月1500元租房补贴",
                },
                "duration": "连续24个月",
            },
            "application_info": {
                "application_deadline": None,
                "accepting_department": "所在地住建部门",
                "application_method": "线上申报",
                "required_materials": ["身份证", "劳动合同", "无房证明", "租房合同"],
            },
        },
    },
    {
        "policy_id": None,
        "title": "退役军人创业扶持政策",
        "doc_number": "闽退役军人〔2024〕15号",
        "department": "福建省退役军人事务厅",
        "publish_date": date(2024, 6, 1),
        "effective_date": date(2024, 7, 1),
        "expiry_date": None,
        "level": "省级",
        "region_code": "35",
        "region_name": "福建省",
        "target_audience": "individual",
        "policy_types": ["就业扶持"],
        "tags": ["退役军人", "创业", "贷款"],
        "content_text": "支持退役军人自主创业，提供创业贷款贴息和一次性创业补贴...",
        "parse_result": {
            "policy_type": ["就业扶持"],
            "target_audience": "individual",
            "region_scope": {
                "provinces": ["35"],
                "cities": [],
                "scope_type": "全省",
            },
            "personal_requirements": {
                "age_min": None,
                "age_max": 60,
                "education_min": None,
                "employment_status": ["self_employed"],
                "hukou_requirement": None,
                "income_max": None,
                "social_security_years_min": None,
                "housing_requirement": None,
                "special_identity": ["退役军人"],
                "marital_status": None,
                "dependents_requirement": None,
            },
            "support_content": {
                "type": "创业扶持",
                "amount": {
                    "type": "max",
                    "max_value": 100000,
                    "description": "一次性创业补贴+贷款贴息",
                },
                "duration": "一次性",
            },
            "application_info": {
                "application_deadline": None,
                "accepting_department": "退役军人事务部门",
                "application_method": "线下申报",
                "required_materials": ["身份证", "退役军人证", "营业执照"],
            },
        },
    },
    {
        "policy_id": None,
        "title": "福州市公租房申请",
        "doc_number": "榕保障〔2024〕3号",
        "department": "福州市住建局",
        "publish_date": date(2024, 2, 15),
        "effective_date": date(2024, 3, 1),
        "expiry_date": None,
        "level": "市级",
        "region_code": "3501",
        "region_name": "福建省福州市",
        "target_audience": "individual",
        "policy_types": ["住房保障"],
        "tags": ["公租房", "保障房", "住房"],
        "content_text": "面向住房困难家庭提供公租房保障...",
        "parse_result": {
            "policy_type": ["住房保障"],
            "target_audience": "individual",
            "region_scope": {
                "provinces": ["35"],
                "cities": ["3501"],
                "scope_type": "全市",
            },
            "personal_requirements": {
                "age_min": 18,
                "age_max": None,
                "education_min": None,
                "employment_status": [],
                "hukou_requirement": "本地户籍",
                "income_max": 50000,
                "social_security_years_min": 1,
                "housing_requirement": "无自有住房",
                "special_identity": [],
                "marital_status": None,
                "dependents_requirement": None,
            },
            "support_content": {
                "type": "住房保障",
                "amount": {
                    "type": "subsidized_housing",
                    "description": "公租房租金远低于市场价",
                },
                "duration": "长期",
            },
            "application_info": {
                "application_deadline": None,
                "accepting_department": "福州市住房保障中心",
                "application_method": "线上+线下",
                "required_materials": ["身份证", "户籍证明", "收入证明", "无房证明"],
            },
        },
    },
    {
        "policy_id": None,
        "title": "福建省高层次人才落户安家费",
        "doc_number": "闽人才〔2024〕22号",
        "department": "福建省委人才工作领导小组",
        "publish_date": date(2024, 5, 10),
        "effective_date": date(2024, 6, 1),
        "expiry_date": None,
        "level": "省级",
        "region_code": "35",
        "region_name": "福建省",
        "target_audience": "individual",
        "policy_types": ["人才政策"],
        "tags": ["人才", "落户", "安家费", "高层次"],
        "content_text": "对引进的高层次人才给予落户便利和安家费补贴...",
        "parse_result": {
            "policy_type": ["人才政策"],
            "target_audience": "individual",
            "region_scope": {
                "provinces": ["35"],
                "cities": [],
                "scope_type": "全省",
            },
            "personal_requirements": {
                "age_min": None,
                "age_max": 55,
                "education_min": "硕士",
                "employment_status": ["employed"],
                "hukou_requirement": None,
                "income_max": None,
                "social_security_years_min": None,
                "housing_requirement": None,
                "special_identity": ["海归", "高层次人才"],
                "marital_status": None,
                "dependents_requirement": None,
            },
            "support_content": {
                "type": "安家费",
                "amount": {
                    "type": "max",
                    "max_value": 2000000,
                    "description": "按人才等级给予安家费",
                },
                "duration": "一次性",
            },
            "application_info": {
                "application_deadline": None,
                "accepting_department": "省委人才办",
                "application_method": "线上申报",
                "required_materials": ["身份证", "学历学位证书", "人才认定证明"],
            },
        },
    },
]


async def seed_policies(db) -> int:
    """写入种子政策数据"""
    from sqlalchemy import select

    # 检查是否已有数据
    result = await db.execute(select(Policy).limit(1))
    if result.scalar_one_or_none():
        print("⚠ 政策数据已存在，跳过种子写入")
        return 0

    count = 0
    for pol_data in SEED_POLICIES:
        pol_data["policy_id"] = gen_policy_id()
        policy = Policy(**pol_data)
        db.add(policy)
        count += 1

    await db.flush()
    print(f"✓ 写入 {count} 条政策")
    return count


async def seed_enterprise(db) -> str | None:
    """写入示例企业（宁德时代）"""
    from sqlalchemy import select

    result = await db.execute(select(Enterprise).limit(1))
    if result.scalar_one_or_none():
        print("⚠ 企业数据已存在，跳过种子写入")
        return None

    # 创建用户
    user = User(
        id=gen_user_id(),
        name="宁德时代管理员",
        user_type="enterprise",
        profile_completeness=78,
    )
    db.add(user)
    await db.flush()

    # 创建企业
    ent = Enterprise(
        enterprise_id=gen_enterprise_id(),
        user_id=user.id,
        credit_code="91350900587536669K",
        name="宁德时代新能源科技股份有限公司",
        legal_rep="曾毓群",
        reg_capital=10000000000,
        establish_date=date(2011, 12, 16),
        operating_years=14,
        reg_address="福建省宁德市蕉城区漳湾镇新港路2号",
        industry_code="C3841",
        industry_name="锂离子电池制造",
        industry_tags=["新能源", "动力电池", "储能", "锂电池"],
        enterprise_status="active",
        revenue_estimate="50亿-100亿",
        employee_count=50000,
        scale_level="大型企业",
        is_above_designated=True,
        qualifications=["高新技术企业"],
        invention_patents=1800,
        rd_ratio="5-8%",
        business_scope_detail="锂离子电池、动力电池系统、储能系统的研发、生产和销售",
        data_source="api",
    )
    db.add(ent)
    await db.flush()

    print(f"✓ 写入示例企业: {ent.name} (user={user.id})")
    return ent.enterprise_id


async def seed_individual(db) -> str | None:
    """写入示例个人（张三）"""
    from sqlalchemy import select

    result = await db.execute(select(Individual).where(Individual.name == "张三"))
    existing = result.scalar_one_or_none()
    if existing:
        print("⚠ 张三 已存在，跳过种子写入")
        return existing.individual_id

    user = User(
        id=gen_user_id(),
        name="张三",
        user_type="individual",
        profile_completeness=65,
    )
    db.add(user)
    await db.flush()

    ind = Individual(
        individual_id=gen_individual_id(),
        user_id=user.id,
        name="张三",
        gender="男",
        birth_date=date(1996, 5, 15),
        age=30,
        hukou_region_code="350100",
        hukou_region_name="福建省福州市",
        hukou_type="城镇",
        current_region_code="350100",
        current_region_name="福建省福州市",
        education="本科",
        graduation_school="厦门大学",
        graduation_year=2018,
        major="计算机科学",
        employment_status="employed",
        employer_name="某科技有限公司",
        employer_type="民营企业",
        occupation="软件工程师",
        monthly_income=15000,
        annual_income=180000,
        social_security_years=5,
        marital_status="未婚",
        has_children=False,
        children_count=0,
        housing_type="rent",
        has_house_in_city=False,
        special_identities=[],
    )
    db.add(ind)
    await db.flush()

    print(f"✓ 写入示例个人: {ind.name} (user={user.id})")
    return ind.individual_id


async def seed_individual_lisi(db) -> str | None:
    """写入示例个人（李四）

    李四定位为"应届低收入已就业"画像，用于 demo 对比张三（中高收入已稳定）
    预期能匹配 3 条个人政策：高校毕业生就业补贴、新就业人员租房补贴、公租房申请。
    """
    from sqlalchemy import select

    result = await db.execute(select(Individual).where(Individual.name == "李四"))
    existing = result.scalar_one_or_none()
    if existing:
        print("⚠ 李四 已存在，跳过种子写入")
        return existing.individual_id

    user = User(
        id=gen_user_id(),
        name="李四",
        user_type="individual",
        profile_completeness=70,
    )
    db.add(user)
    await db.flush()

    ind = Individual(
        individual_id=gen_individual_id(),
        user_id=user.id,
        name="李四",
        gender="男",
        birth_date=date(2002, 7, 20),
        age=24,
        hukou_region_code="350100",
        hukou_region_name="福建省福州市",
        hukou_type="城镇",
        current_region_code="350100",
        current_region_name="福建省福州市",
        education="本科",
        graduation_school="福州大学",
        graduation_year=2026,
        major="软件工程",
        employment_status="employed",
        employer_name="某互联网初创公司",
        employer_type="民营企业",
        occupation="初级开发工程师",
        monthly_income=4000,
        annual_income=48000,
        social_security_years=1,
        marital_status="未婚",
        has_children=False,
        children_count=0,
        housing_type="rent",
        has_house_in_city=False,
        special_identities=["应届毕业生"],
    )
    db.add(ind)
    await db.flush()

    print(f"✓ 写入示例个人: {ind.name} (user={user.id})")
    return ind.individual_id


async def vectorize_all_policies(db):
    """将所有政策向量化进 VectorStore"""
    from sqlalchemy import select

    result = await db.execute(select(Policy))
    policies = result.scalars().all()

    if not policies:
        return

    embedding = get_embedding_client()
    store = get_vector_store()
    vectorizer = ProfileVectorizer(embedding, store)

    print(f"\n向量化 {len(policies)} 条政策...")
    for pol in policies:
        try:
            vec_id = await vectorizer.vectorize_policy(pol, pol.policy_id)
            pol.vector_id = vec_id
        except Exception as e:
            print(f"  ✗ 政策向量化失败: {pol.title} - {e}")

    await db.flush()
    print(f"✓ 政策向量化完成")


async def main():
    """主流程"""
    print("=" * 60)
    print("种子数据初始化...")
    print("=" * 60)

    # 确保表已创建
    await init_db()

    async with async_session_factory() as db:
        # 1. 政策
        pol_count = await seed_policies(db)

        # 2. 企业
        ent_id = await seed_enterprise(db)

        # 3. 个人
        ind_zhangsan_id = await seed_individual(db)
        ind_lisi_id = await seed_individual_lisi(db)

        # 4. 向量化政策
        await vectorize_all_policies(db)

        await db.commit()

    print("\n" + "=" * 60)
    print("种子数据初始化完成!")
    print(f"  - 政策: {pol_count} 条（5 企业 + 5 个人）")
    print(f"  - 企业: 宁德时代 (ent_id={ent_id})")
    print(f"  - 个人: 张三 (ind_id={ind_zhangsan_id})")
    print(f"  - 个人: 李四 (ind_id={ind_lisi_id})")
    print(f"  - 政策向量已入库")
    print("=" * 60)

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
