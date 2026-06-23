"""Agent 工具函数（节点调用的能力）

- classify_intent / rule_classify_intent: 意图分类（LLM + 规则兜底）
- extract_profile / rule_extract_profile: 画像信息提取
- retrieve_policies: 政策检索（向量召回 + 关键词兜底）
- build_qa_context: 构造 RAG 上下文
- format_match_results: 把 MatchPipeline 输出格式化为对话文案
- generate_followups: 规则生成建议追问
- resolve_entity: 按 user_id 解析企业/个人实体
"""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.embedding_client import EmbeddingClient
from app.core.llm_client import LLMClient
from app.core.vector_store import VectorStore
from app.models.enterprise import Enterprise
from app.models.individual import Individual
from app.models.policy import Policy
from app.models.user import User
from app.services.profile.profile_vectorizer import (
    COLLECTION_POLICY,
    ProfileVectorizer,
)

logger = logging.getLogger(__name__)

# 意图白名单
INTENTS = ("policy_qa", "profile_match", "profile_update", "general")

# 信息提取允许的字段（用于过滤 LLM 输出，防止脏字段写入 ORM）
INDIVIDUAL_FIELDS = {
    "age", "gender", "current_region_name", "current_region_code",
    "education", "graduation_year", "employment_status", "monthly_income",
    "social_security_years", "marital_status", "has_children", "housing_type",
    "special_identities",
}
ENTERPRISE_FIELDS = {
    "industry_name", "industry_tags", "revenue_estimate", "employee_count",
    "scale_level", "qualifications", "rd_ratio",
}

# 福建九地市 → 地域码（与 region_util 市级码口径一致）
REGION_MAP = {
    "福州": ("3501", "福州市"),
    "厦门": ("3502", "厦门市"),
    "宁德": ("3509", "宁德市"),
    "泉州": ("3505", "泉州市"),
    "莆田": ("3503", "莆田市"),
    "漳州": ("3506", "漳州市"),
    "龙岩": ("3508", "龙岩市"),
    "三明": ("3504", "三明市"),
    "南平": ("3507", "南平市"),
}


# ============================================================
# 意图分类
# ============================================================
_GENERAL_PATTERNS = (
    "你好", "您好", "hi", "hello", "谢谢", "感谢", "在吗", "你是谁",
    "早上好", "下午好", "晚上好",
)
_UPDATE_PATTERNS = (
    "搬到", "搬了", "搬迁", "结婚", "离婚", "生子", "生孩子", "有孩子了",
    "毕业了", "毕业", "研究生毕业", "博士毕业", "硕士毕业", "入职", "离职",
    "辞职", "换工作", "涨薪", "加薪", "降薪", "考上", "退休", "创业",
    "营收", "上市", "获得", "认定",
)
_MATCH_PATTERNS = (
    "我能申请", "我可以申请", "能申请什么", "能申请哪些", "能申请吗", "能申请",
    "我符合", "符合哪些", "符合什么", "符合条件吗", "适合我", "适合哪些",
    "能享受", "能拿什么", "能拿哪些", "帮我匹配", "帮我看看", "帮我找",
    "给我推荐政策", "推荐政策",
)
_QA_PATTERNS = (
    "怎么申请", "如何申请", "申请流程", "申报流程", "申报", "补贴多少", "多少钱",
    "条件是什么", "有什么条件", "申报条件", "申请条件", "是什么", "什么是",
    "截止", "什么时候", "要求是什么", "资质要求", "办理", "范围", "哪些要求",
)


def rule_classify_intent(text: str) -> tuple[str, float]:
    """规则兜底意图分类（确定性）"""
    t = (text or "").strip()
    if not t:
        return "general", 0.5
    low = t.lower()

    if any(p in low for p in _GENERAL_PATTERNS):
        return "general", 0.85
    if any(p in t for p in _UPDATE_PATTERNS):
        return "profile_update", 0.7
    if any(p in t for p in _MATCH_PATTERNS):
        return "profile_match", 0.75
    if any(p in t for p in _QA_PATTERNS):
        return "policy_qa", 0.7
    # 看起来像问句
    if any(ch in t for ch in ("？", "?", "吗", "什么", "怎么", "如何", "哪")):
        return "policy_qa", 0.55
    return "general", 0.5


async def classify_intent(text: str, llm: LLMClient) -> tuple[str, float]:
    """意图分类：真实 LLM 优先，失败/mock 时规则兜底"""
    if llm.backend_name == "mock":
        return rule_classify_intent(text)
    try:
        result = await llm.chat_completion_json(
            messages=[
                {"role": "system", "content": __import__("app.agent.prompts", fromlist=["INTENT_PROMPT"]).INTENT_PROMPT},
                {"role": "user", "content": text},
            ],
            temperature=0.0,
            max_tokens=128,
        )
        intent = str(result.get("intent", "")).strip()
        conf = result.get("confidence", 0.5)
        if intent in INTENTS:
            try:
                conf = float(conf)
            except (TypeError, ValueError):
                conf = 0.6
            return intent, conf
        logger.warning("LLM 意图输出非法 %r，规则兜底", result)
    except Exception as e:
        logger.warning("LLM 意图分类失败，规则兜底: %s", e)
    return rule_classify_intent(text)


# ============================================================
# 信息提取
# ============================================================
def _parse_money(text: str) -> Optional[int]:
    """从文本解析月收入（元），返回整数"""
    m = re.search(r"月(?:薪|收入|工资)\s*([\d.]+)\s*(万|千|k|元)?", text)
    if not m:
        # "月薪6000" 已被上面匹配；这里兜底纯数字 + 元
        m = re.search(r"([\d.]+)\s*元\s*[/／]?\s*月", text)
        if not m:
            return None
    num = float(m.group(1))
    unit = (m.group(2) or "").lower() if m.lastindex and m.group(2) else ""
    if unit in ("万",):
        return int(num * 10000)
    if unit in ("千", "k"):
        return int(num * 1000)
    return int(num)


def rule_extract_profile(text: str, user_type: str) -> dict[str, Any]:
    """规则兜底信息提取（确定性）"""
    t = text or ""
    out: dict[str, Any] = {}

    # 地域
    for kw, (code, name) in REGION_MAP.items():
        if kw in t:
            out["current_region_name"] = name
            out["current_region_code"] = code
            break

    if user_type == "individual":
        # 学历
        if "博士" in t:
            out["education"] = "博士"
        elif "硕士" in t or "研究生" in t:
            out["education"] = "硕士"
        elif "本科" in t:
            out["education"] = "本科"
        elif "大专" in t:
            out["education"] = "大专"
        elif "高中" in t:
            out["education"] = "高中及以下"
        # 就业状态
        if "在职" in t or "就业" in t or ("工作" in t and "没工作" not in t):
            out["employment_status"] = "employed"
        elif "失业" in t or "待业" in t or "没工作" in t:
            out["employment_status"] = "unemployed"
        elif "自由职业" in t:
            out["employment_status"] = "self_employed"
        elif "学生" in t or "在读" in t:
            out["employment_status"] = "student"
        elif "退休" in t:
            out["employment_status"] = "retired"
        # 收入
        money = _parse_money(t)
        if money is not None:
            out["monthly_income"] = money
        # 住房
        if "租房" in t:
            out["housing_type"] = "rent"
        elif "自有住房" in t or ("有房" in t and "没房" not in t):
            out["housing_type"] = "own"
        # 婚姻 / 子女
        if "结婚" in t or "已婚" in t:
            out["marital_status"] = "已婚"
        elif "未婚" in t:
            out["marital_status"] = "未婚"
        if "有孩子" in t or "有小孩" in t or "有子女" in t or "生了孩子" in t:
            out["has_children"] = True
        # 年龄
        m = re.search(r"(\d{1,3})\s*岁", t)
        if m:
            out["age"] = int(m.group(1))
        # 社保
        m = re.search(r"社保\s*(\d{1,2})\s*年", t)
        if m:
            out["social_security_years"] = int(m.group(1))
        # 毕业
        m = re.search(r"(\d{4})\s*年?\s*毕业", t)
        if m:
            out["graduation_year"] = int(m.group(1))
        # 特殊身份
        if "退役军人" in t or "退伍" in t:
            out["special_identities"] = ["退役军人"]
    else:  # enterprise
        industries = {
            "新能源": "新能源", "锂电池": "锂离子电池", "电池": "新能源",
            "信息技术": "信息技术", "软件": "信息技术", "集成电路": "信息技术",
            "制造业": "制造业", "生物医药": "生物医药", "农业": "农业",
        }
        for kw, name in industries.items():
            if kw in t:
                out["industry_name"] = name
                break
        if "高新技术企业" in t or "高新企业" in t:
            out.setdefault("qualifications", [])
            if "高新技术企业" not in out["qualifications"]:
                out["qualifications"].append("高新技术企业")
        m = re.search(r"营收\s*([\d.]+)\s*(亿|万)?", t)
        if m:
            num = m.group(1)
            unit = m.group(2) or ""
            out["revenue_estimate"] = f"{num}{unit}" if unit else num
        m = re.search(r"(\d+)\s*人", t)
        if m and "员工" in t or (m and "人" in t and ("公司" in t or "企业" in t)):
            out["employee_count"] = int(m.group(1))
        if "大型" in t:
            out["scale_level"] = "大型"
        elif "中型" in t:
            out["scale_level"] = "中型"
        elif "小型" in t:
            out["scale_level"] = "小型"
        elif "微型" in t:
            out["scale_level"] = "微型"

    return out


async def extract_profile(
    text: str, user_type: str, llm: LLMClient
) -> dict[str, Any]:
    """信息提取：真实 LLM 优先，失败/mock 时规则兜底"""
    from app.agent.prompts import build_extract_prompt

    rule_result = rule_extract_profile(text, user_type)

    if llm.backend_name == "mock":
        return rule_result

    fields = (
        __import__("app.agent.prompts", fromlist=["INDIVIDUAL_EXTRACT_FIELDS", "ENTERPRISE_EXTRACT_FIELDS"])
    )
    schema = (
        fields.INDIVIDUAL_EXTRACT_FIELDS
        if user_type == "individual"
        else fields.ENTERPRISE_EXTRACT_FIELDS
    )
    allowed = INDIVIDUAL_FIELDS if user_type == "individual" else ENTERPRISE_FIELDS

    try:
        result = await llm.chat_completion_json(
            messages=[
                {"role": "system", "content": build_extract_prompt(user_type, schema)},
                {"role": "user", "content": text},
            ],
            temperature=0.0,
            max_tokens=512,
        )
        if isinstance(result, dict) and result:
            cleaned = {k: v for k, v in result.items() if k in allowed and v is not None}
            if cleaned:
                return cleaned
    except Exception as e:
        logger.warning("LLM 信息提取失败，规则兜底: %s", e)
    return rule_result


# ============================================================
# 政策检索（RAG）
# ============================================================
async def retrieve_policies(
    db: AsyncSession,
    query: str,
    embedding: EmbeddingClient,
    store: VectorStore,
    top_k: int = 5,
) -> list[Policy]:
    """向量召回优先；store 为空时降级关键词检索"""
    policy_ids: list[str] = []
    try:
        qvec = await embedding.embed(query)
        hits = await store.search(
            collection=COLLECTION_POLICY,
            query_vector=qvec,
            top_k=top_k,
        )
        policy_ids = [
            h.get("metadata", {}).get("policy_id")
            for h in hits
            if h.get("metadata", {}).get("policy_id")
        ]
    except Exception as e:
        logger.warning("政策向量检索失败，走关键词兜底: %s", e)

    if policy_ids:
        stmt = select(Policy).where(
            Policy.policy_id.in_(policy_ids), Policy.status == "active"
        )
        result = await db.execute(stmt)
        policies = {p.policy_id: p for p in result.scalars().all()}
        # 保持相似度排序
        ordered = [policies[pid] for pid in policy_ids if pid in policies]
        if ordered:
            return ordered

    # 关键词兜底：按标题/标签/content_text 与 query 的 token 重叠打分
    return await _keyword_retrieve(db, query, top_k)


async def _keyword_retrieve(
    db: AsyncSession, query: str, top_k: int
) -> list[Policy]:
    stmt = select(Policy).where(Policy.status == "active")
    result = await db.execute(stmt)
    all_policies = list(result.scalars().all())

    tokens = {w for w in re.split(r"[\s，。、,.;:!?？]+", query) if len(w) >= 2}

    def score(p: Policy) -> int:
        s = 0
        title = p.title or ""
        tags = p.tags or []
        content = p.content_text or ""
        for tok in tokens:
            if tok in title:
                s += 5
            if any(tok in (t or "") for t in tags):
                s += 3
            if tok in content:
                s += 1
        return s

    scored = sorted(all_policies, key=score, reverse=True)
    # 至少返回有得分的；全 0 时仍返回前 top_k 兜底
    positive = [p for p in scored if score(p) > 0]
    return (positive or scored)[:top_k]


def build_qa_context(policies: list[Policy]) -> str:
    """构造 RAG 上下文文本"""
    if not policies:
        return "（未检索到相关政策）"
    blocks = []
    for i, p in enumerate(policies, 1):
        summary = ProfileVectorizer._build_policy_summary(p)
        dept = p.department or "未知部门"
        blocks.append(f"[{i}] 政策ID: {p.policy_id}\n标题: {p.title}\n发文: {dept}\n摘要: {summary}")
    return "\n\n".join(blocks)


# ============================================================
# 匹配结果格式化
# ============================================================
def format_match_results(match_response: dict[str, Any], user_type: str) -> str:
    """把 MatchPipeline 输出格式化为对话文案"""
    items = match_response.get("items") or []
    suggestions = match_response.get("suggestions") or []
    total = match_response.get("total", len(items))

    if not items:
        return (
            "暂未匹配到符合条件的政策。\n"
            "建议先完善画像信息（如地域、行业/学历、收入等），"
            "我可以帮你看看哪些政策适合。"
        )

    subject = "贵公司" if user_type == "enterprise" else "您"
    lines = [f"为{subject}匹配到 {total} 条相关政策：\n"]
    for i, it in enumerate(items, 1):
        title = it.get("policy_title") or it.get("policy_id", "")
        score = it.get("match_score", 0)
        level = it.get("match_level", "")
        rec = it.get("recommendation", "")
        support = it.get("support_summary", "")
        days = it.get("days_remaining")

        head = f"{i}. 【{title}】（匹配度 {score} · {level} · {rec}）"
        body_parts = []
        if support:
            body_parts.append(f"扶持内容：{support}")
        if days is not None:
            body_parts.append(f"申报剩余约 {days} 天")
        lines.append(head)
        if body_parts:
            lines.append("   " + "；".join(body_parts))

    if suggestions:
        lines.append("\n💡 完善画像建议：")
        for s in suggestions[:3]:
            lines.append(f"   · {s}")

    return "\n".join(lines)


# ============================================================
# 建议追问（规则）
# ============================================================
def generate_followups(
    intent: str, matched_policies: list[dict[str, Any]], user_type: str
) -> list[str]:
    followups: list[str] = []
    if intent == "profile_match" and matched_policies:
        first = matched_policies[0]
        title = first.get("policy_title") or "第一条政策"
        followups.append(f"想了解「{title}」的申报流程吗？")
        followups.append("这些政策的申报截止时间分别是？")
        followups.append("我的信息有变化，重新匹配一下")
    elif intent == "profile_update":
        followups.append("用更新后的信息重新帮我匹配政策")
        followups.append("我现在能申请哪些政策？")
    elif intent == "policy_qa":
        followups.append("这些政策我符合条件吗？")
        followups.append("申报需要准备哪些材料？")
        followups.append("我能申请什么政策？")
    else:  # general
        followups.append("我能申请什么政策？")
        followups.append("高新技术企业有什么补贴？")
        followups.append("研发费用加计扣除怎么申请？")
    return followups[:3]


# ============================================================
# 实体解析
# ============================================================
async def resolve_entity(
    db: AsyncSession, user_id: str
) -> tuple[Optional[User], Optional[Any], Optional[str]]:
    """按 user_id 解析 User + 关联实体 + 实体ID

    Returns:
        (user, entity, entity_id) —— entity 为 Enterprise 或 Individual 或 None
    """
    user = await db.get(User, user_id)
    if user is None:
        return None, None, None

    if user.user_type == "enterprise":
        stmt = select(Enterprise).where(Enterprise.user_id == user_id)
        ent = (await db.execute(stmt)).scalar_one_or_none()
        return user, ent, (ent.enterprise_id if ent else None)
    else:
        stmt = select(Individual).where(Individual.user_id == user_id)
        ind = (await db.execute(stmt)).scalar_one_or_none()
        return user, ind, (ind.individual_id if ind else None)
