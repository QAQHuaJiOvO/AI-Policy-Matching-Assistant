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

import json
import logging
import re
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.prompts import INTENT_PROMPT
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
INTENTS = ("policy_qa", "profile_match", "profile_update", "policy_eligibility", "general")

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
    "毕业了", "研究生毕业", "博士毕业", "硕士毕业", "刚毕业", "已毕业",
    "入职", "离职", "辞职", "换工作", "涨薪", "加薪", "降薪",
    "考上", "退休", "创业", "营收", "上市", "获得", "认定为",
)
# 开放式推荐（未指代某条具体政策，要一批）
_MATCH_PATTERNS = (
    "我能申请", "我可以申请", "能申请什么", "能申请哪些",
    "符合哪些", "符合什么", "适合我", "适合哪些",
    "能享受", "能拿什么", "能拿哪些", "帮我匹配", "帮我看看", "帮我找",
    "给我推荐政策", "推荐政策",
)
# 单政策资格问句（用精确词组，避免误伤"符合哪些/符合什么"等开放式表达）
_ELIGIBILITY_PATTERNS = (
    "能申请吗", "可以申请吗", "我符合", "符合吗", "符合条件吗",
    "够资格", "够不够", "够条件", "能申领吗", "我能拿吗", "有资格",
)
_QA_PATTERNS = (
    "怎么申请", "如何申请", "申请流程", "申报流程", "申报", "补贴多少", "多少钱",
    "条件是什么", "有什么条件", "申报条件", "申请条件", "是什么", "什么是",
    "截止", "什么时候", "要求是什么", "资质要求", "办理", "范围", "哪些要求",
)

# 指代某条具体政策的信号词（规则层粗判，精确识别交给 LLM）
_POLICY_REF_HINTS = (
    "这条政策", "那条政策", "此政策", "该政策",
    "编号", "号文", "办法", "细则", "通知", "意见",
)


def _looks_like_policy_reference(text: str) -> bool:
    """启发式判断消息是否指代某条具体政策（纯函数，不查库）"""
    return any(h in text for h in _POLICY_REF_HINTS)


def rule_classify_intent(text: str) -> tuple[str, float]:
    """规则兜底意图分类（确定性）

    判定顺序：general → update → eligibility(资格问句+政策指代) →
    match(开放式推荐) → eligibility(仅资格问句,低置信) → qa → 问句兜底。
    """
    t = (text or "").strip()
    if not t:
        return "general", 0.5
    low = t.lower()

    if any(p in low for p in _GENERAL_PATTERNS):
        return "general", 0.85
    if any(p in t for p in _UPDATE_PATTERNS):
        return "profile_update", 0.7

    # 资格问句 + 政策指代信号 → 单政策资格判定（高置信）
    has_elig = any(p in t for p in _ELIGIBILITY_PATTERNS)
    has_ref = _looks_like_policy_reference(t)
    if has_elig and has_ref:
        return "policy_eligibility", 0.75

    if any(p in t for p in _MATCH_PATTERNS):
        return "profile_match", 0.75

    # 仅有资格问句、无明确指代：低置信 eligibility，交给下游定位/LLM 补全
    if has_elig:
        return "policy_eligibility", 0.55

    if any(p in t for p in _QA_PATTERNS):
        return "policy_qa", 0.7
    # 看起来像问句
    if any(ch in t for ch in ("？", "?", "吗", "什么", "怎么", "如何", "哪")):
        return "policy_qa", 0.55
    return "general", 0.5


def _build_intent_messages(
    text: str, history: Optional[list[tuple[str, str]]] = None
) -> list[dict[str, str]]:
    """构造意图分类 messages：system + 对话历史 + 当前用户消息。

    history 为 ``(role, content)`` 列表；role 归一为 user/assistant，空内容跳过。
    反问/省略/指代句脱离上下文无法定意图，需把上文一并喂给 LLM（见 INTENT_PROMPT 要点 0）。
    """
    messages: list[dict[str, str]] = [{"role": "system", "content": INTENT_PROMPT}]
    for role, content in (history or []):
        c = str(content or "").strip()
        if not c:
            continue
        r = "assistant" if role in ("assistant", "ai") else "user"
        messages.append({"role": r, "content": c})
    messages.append({"role": "user", "content": text})
    return messages


async def classify_intent(
    text: str,
    llm: LLMClient,
    history: Optional[list[tuple[str, str]]] = None,
) -> tuple[str, float]:
    """意图分类：真实 LLM 优先，失败/mock 时规则兜底。

    history: 最近几轮对话 ``(role, content)``，role ∈ {"user","assistant"}。
    反问/省略/指代句（「政策库里不是有吗」「那我能申请吗」「这条呢」）单看一句无法
    定意图，需把上文喂给 LLM 结合判断；mock/规则路径不使用历史（规则只看当前文本）。

    额外保险：真实 LLM 若判成最弱的 ``general``，再跑一次规则兜底——规则对闲聊先判
    general，对含「吗/？」等问句信号的反问句判 policy_qa，能纠正 LLM 脱离上下文时
    把政策相关反问误判为 general 的情况（见 INTENT_PROMPT 判别要点 0）。
    """
    if llm.backend_name == "mock":
        return rule_classify_intent(text)
    try:
        result = await llm.chat_completion_json(
            messages=_build_intent_messages(text, history),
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
            # LLM 判 general（最弱）时回退规则：规则见反问/问句信号会判 policy_qa 等，
            # 纠正 LLM 把「政策库里不是有吗」误判 general；规则也判 general（纯闲聊）则照旧。
            if intent == "general":
                r_intent, r_conf = rule_classify_intent(text)
                if r_intent != "general":
                    return r_intent, r_conf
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


def _tokenize_query(query: str) -> set[str]:
    """把查询切成 token 集合，供关键词检索匹配标题/标签/正文的子串。

    单纯按空白/标点切分对「无空格中文」无效：整句会变成一个长 token，匹配不到
    任何标题子串（如「高新技术企业有哪些补贴政策」）。故对连续 CJK 片段额外做
    2~4 字滑窗 n-gram，让这类查询能拆出「高新技术」「企业」「技术」「补贴」等
    有意义子串；连续拉丁/数字片段保持整词（小写，英文「API」不被拆碎）。
    单字符无区分度，丢弃。
    """
    tokens: set[str] = set()
    for chunk in re.split(r"[\s，。、,.;:!?？()（）【】《》\"']+", query or ""):
        chunk = chunk.strip()
        if len(chunk) < 2:
            continue
        # 拆出连续 CJK 段 与 连续非 CJK 段，分别处理
        for seg in re.findall(r"[一-鿿]+|[^一-鿿]+", chunk):
            seg = seg.strip()
            if len(seg) < 2:
                continue
            if re.fullmatch(r"[一-鿿]+", seg):
                # CJK 片段：2~4 字滑窗
                for n in (2, 3, 4):
                    for i in range(len(seg) - n + 1):
                        tokens.add(seg[i : i + n])
            else:
                # 拉丁/数字片段：整词小写
                tokens.add(seg.lower())
    return tokens


def _score_policy(p: Any, tokens: set[str]) -> int:
    """按 token 与政策标题/标签/正文的重叠打分（关键词检索用）。

    权重随 token 长度递增：长 token（如 4 字「高新技术」）更具体、权重更高，
    以压制 n-gram 引入的 2 字噪声 token（如「有哪」「些补」）；正文统一弱权重
    （+1）避免长文本噪声。仅读 p.title / p.tags / p.content_text，可用任意带
    这三个属性的对象（含 types.SimpleNamespace）。
    """
    s = 0
    title = p.title or ""
    tags = p.tags or []
    content = p.content_text or ""
    for tok in tokens:
        w = len(tok)  # 2~4，长 token 更具区分度
        if tok in title:
            s += w
        if any(tok in (t or "") for t in tags):
            s += w
        if tok in content:
            s += 1
    return s


async def _keyword_retrieve(
    db: AsyncSession, query: str, top_k: int
) -> list[Policy]:
    stmt = select(Policy).where(Policy.status == "active")
    result = await db.execute(stmt)
    all_policies = list(result.scalars().all())

    tokens = _tokenize_query(query)
    # 预计算每条得分，避免排序与过滤各算一遍
    with_score = [(_score_policy(p, tokens), p) for p in all_policies]
    with_score.sort(key=lambda x: x[0], reverse=True)
    # 至少返回有得分的；全 0 时仍返回前 top_k 兜底
    positive = [p for s, p in with_score if s > 0]
    return (positive or [p for _, p in with_score])[:top_k]


def _policy_mentioned(pol: Policy, text: str) -> bool:
    """政策标题或任一 tag 是否作为子串出现在 text 里（避免检索兜底假命中）"""
    if not text:
        return False
    title = pol.title or ""
    if title and title in text:
        return True
    return any((t or "") and t in text for t in (pol.tags or []))


async def resolve_policy(
    db: AsyncSession,
    user_text: str,
    prior_messages: list,
    embedding: EmbeddingClient,
    store: VectorStore,
    target_policy_id: Optional[str] = None,
) -> tuple[Optional[Policy], str]:
    """资格判定：三路定位目标政策。

    优先级：前端传入 policy_id > 从用户文本抓名 > 从对话历史回退。
    返回 (policy 或 None, source)，source ∈
    {"explicit_id", "text_extract", "history", "not_found"}。
    """
    # 路1：前端显式传入
    if target_policy_id:
        pol = await db.get(Policy, target_policy_id)
        if pol is not None and pol.status == "active":
            return pol, "explicit_id"
        logger.info("resolve_policy: policy_id=%s 无效或非 active，回退", target_policy_id)

    # 路2：从用户当前消息抓名（要求标题/tag 子串出现在文本里，避免兜底假命中）
    if user_text and user_text.strip():
        hits = await retrieve_policies(db, user_text, embedding, store, top_k=3)
        for cand in hits:
            if _policy_mentioned(cand, user_text):
                return cand, "text_extract"

    # 路3：扫对话历史最近几条 AI 回复，检索 + 子串校验
    ai_texts: list[str] = []
    for msg in reversed(prior_messages or []):
        if getattr(msg, "type", None) == "ai":
            content = str(getattr(msg, "content", "") or "").strip()
            if content:
                ai_texts.append(content)
        if len(ai_texts) >= 4:
            break
    for content in ai_texts:
        hits = await retrieve_policies(db, content, embedding, store, top_k=1)
        for cand in hits:
            if _policy_mentioned(cand, content):
                return cand, "history"

    return None, "not_found"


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
# 资格判定报告 + 改进建议（policy_eligibility 节点用）
# ============================================================
def format_eligibility_report(
    item: dict[str, Any],
    policy_title: str,
    user_type: str,
    suggestions: Optional[dict[str, str]] = None,
    source: str = "explicit_id",
) -> str:
    """把单条精细匹配结果格式化为资格判定对话文案。

    消费 condition_analysis，渲染「政策要求 vs 我的情况 + ✅/❌/⚠️」，
    附综合结论、改进建议、信息不足追问。修复原 format_match_results
    丢弃 condition_analysis 的问题。
    """
    suggestions = suggestions or {}
    conditions = item.get("condition_analysis") or []
    score = item.get("match_score", 0)
    level = item.get("match_level", "")
    rec = item.get("recommendation", "")
    support = item.get("support_summary", "")
    subject = "贵公司" if user_type == "enterprise" else "您"

    lines = [f"针对【{policy_title}】的资格判定：\n"]

    # 误判兜底：非显式 policy_id 定位时，提示用户可纠错
    if source in ("text_extract", "history"):
        lines.append("（为您判定最相关的政策，如非此政策请直接说出政策名）\n")

    lines.append("📋 政策条件逐条核对：")
    missing_info: list[str] = []
    failed: list[str] = []
    if not conditions:
        lines.append("  （暂未解析出明确条件，建议补充画像后重新评估）")
    else:
        for c in conditions:
            name = c.get("condition", "") or "未命名条件"
            req = c.get("policy_requirement", "") or ""
            status = c.get("entity_status", "") or ""
            met = c.get("met", False)
            exp = c.get("explanation", "") or ""
            is_missing = ("信息不足" in exp) or ("未填写" in exp)
            if met:
                mark, tail = "✅", "满足"
            elif is_missing:
                mark, tail = "⚠️", f"信息不足{('（' + exp + '）') if exp else ''}"
                missing_info.append(name)
            else:
                mark, tail = "❌", f"暂不满足{('（' + exp + '）') if exp else ''}"
                failed.append(name)
            req_part = f"{name}：{req}" if req else name
            status_part = f" — {subject}「{status}」" if status else ""
            lines.append(f"  {mark} {req_part}{status_part}，{tail}")

    if level or rec:
        lines.append(f"\n💡 综合结论：{level}（{score} 分 · {rec}）")
    else:
        lines.append(f"\n💡 综合结论：匹配度 {score} 分")
    if support:
        lines.append(f"   扶持内容：{support}")

    advices = [(n, suggestions[n]) for n in failed if n in suggestions]
    if advices:
        lines.append("改进建议：")
        for n, advice in advices:
            lines.append(f"  · {n}：{advice}")

    if missing_info:
        names = "、".join(f"「{n}」" for n in missing_info)
        lines.append(f"\n{subject}能补充一下{names}吗？这样我能给{subject}更准确的结论。")

    return "\n".join(lines)


async def generate_eligibility_suggestions(
    llm: LLMClient,
    item: dict[str, Any],
    profile: dict[str, Any],
    user_type: str,
    policy_title: str,
) -> dict[str, str]:
    """对 met=false 的条件调一次 LLM 给具体改进建议。

    mock 后端直接返回空 dict（保证测试确定性、零延迟）。
    返回 {condition: advice}。
    """
    failed = [
        c for c in (item.get("condition_analysis") or []) if not c.get("met", False)
    ]
    if not failed:
        return {}
    if llm.backend_name == "mock":
        return {}

    from app.agent.prompts import ELIGIBILITY_SUGGESTION_PROMPT

    profile_summary = ", ".join(
        f"{k}={v}"
        for k, v in profile.items()
        if v not in (None, "", []) and k not in ("id_card_hash", "vector_id", "summary_text")
    )[:300]
    conditions_json = json.dumps(
        [
            {
                "condition": c.get("condition"),
                "policy_requirement": c.get("policy_requirement"),
                "entity_status": c.get("entity_status"),
                "explanation": c.get("explanation"),
            }
            for c in failed
        ],
        ensure_ascii=False,
    )

    try:
        prompt = ELIGIBILITY_SUGGESTION_PROMPT.format(
            policy_title=policy_title,
            user_type=user_type,
            profile_summary=profile_summary,
            conditions_json=conditions_json,
        )
        res = await llm.chat_completion_json(
            messages=[
                {"role": "system", "content": "你是政策顾问。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
            max_tokens=512,
        )
        out: dict[str, str] = {}
        for s in res.get("suggestions") or []:
            if isinstance(s, dict) and s.get("condition") and s.get("advice"):
                out[str(s["condition"])] = str(s["advice"])
        return out
    except Exception as e:
        logger.warning("改进建议 LLM 调用失败，跳过: %s", e)
        return {}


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
    elif intent == "policy_eligibility":
        followups.append("这条政策的申报流程是什么？")
        followups.append("申报需要准备哪些材料？")
        followups.append("我能申请什么其它政策？")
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
