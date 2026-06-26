"""policy_eligibility 意图测试（单政策资格判定）

覆盖：规则分流边界、resolve_policy 三路定位、format_eligibility_report 渲染、
图端到端（企业纯mock / 个人monkeypatch / 无画像兜底 / 找不到政策反问）。
"""

from __future__ import annotations

from app.agent.tools import (
    format_eligibility_report,
    resolve_policy,
    rule_classify_intent,
)
from langchain_core.messages import AIMessage


# ============================================================
# 规则分流边界
# ============================================================
def test_rule_classify_eligibility_boundary():
    # 资格问句 → eligibility
    assert rule_classify_intent("我符合申请福州市高校毕业生就业补贴吗")[0] == "policy_eligibility"
    assert rule_classify_intent("我符合这条政策吗")[0] == "policy_eligibility"
    assert rule_classify_intent("高企培育办法我够资格吗")[0] == "policy_eligibility"
    # 开放式 → match（不回归）
    assert rule_classify_intent("我能申请什么政策")[0] == "profile_match"
    # 问条件本身 → qa（不回归）
    assert rule_classify_intent("高校毕业生就业补贴的申请条件是什么")[0] == "policy_qa"


# ============================================================
# format_eligibility_report 渲染（纯函数）
# ============================================================
def test_format_eligibility_report_marks_and_followup():
    item = {
        "match_score": 70,
        "match_level": "中度匹配",
        "recommendation": "关注申报",
        "support_summary": "一次性1万元",
        "condition_analysis": [
            {"condition": "学历", "policy_requirement": "本科", "entity_status": "本科", "met": True, "explanation": ""},
            {"condition": "就业状态", "policy_requirement": "在职", "entity_status": "待业", "met": False, "explanation": "用户待业"},
            {"condition": "社保年限", "policy_requirement": "≥1年", "entity_status": "", "met": False, "explanation": "信息不足，未填写"},
        ],
    }
    suggestions = {"就业状态": "尽快在福州落实就业，社保缴满后重新评估"}
    report = format_eligibility_report(item, "福州市高校毕业生就业补贴", "individual", suggestions)

    # 三种标记都在
    assert "学历" in report and "✅" in report
    assert "就业状态" in report and "❌" in report
    assert "社保年限" in report and "⚠️" in report
    # 改进建议（仅对 met=false 且有建议的条件）
    assert "尽快在福州落实就业" in report
    # 信息不足追问
    assert "补充" in report
    # 结论
    assert "70" in report and "中度匹配" in report


def test_format_eligibility_report_low_confidence_hint():
    """text_extract/history 定位时，报告提示用户可纠错"""
    item = {
        "match_score": 80,
        "match_level": "高度匹配",
        "recommendation": "建议申报",
        "condition_analysis": [{"condition": "行业", "policy_requirement": "新能源", "entity_status": "新能源", "met": True, "explanation": ""}],
    }
    report = format_eligibility_report(item, "某政策", "enterprise", source="text_extract")
    assert "如非此政策" in report


# ============================================================
# resolve_policy 三路定位
# ============================================================
async def test_resolve_policy_explicit_id(seeded):
    from app.core.embedding_client import get_embedding_client
    from app.core.vector_store import get_vector_store

    async with seeded.sessionmaker() as s:
        pol, source = await resolve_policy(
            s, "我符合吗", [], get_embedding_client(), get_vector_store(),
            target_policy_id=seeded.policy_ids[0],
        )
    assert pol is not None and pol.policy_id == seeded.policy_ids[0]
    assert source == "explicit_id"


async def test_resolve_policy_text_extract(seeded):
    from app.core.embedding_client import get_embedding_client
    from app.core.vector_store import get_vector_store

    async with seeded.sessionmaker() as s:
        pol, source = await resolve_policy(
            s, "我符合福州市高校毕业生就业补贴吗", [],
            get_embedding_client(), get_vector_store(),
        )
    assert pol is not None and pol.title == "福州市高校毕业生就业补贴"
    assert source == "text_extract"


async def test_resolve_policy_history_fallback(seeded):
    from app.core.embedding_client import get_embedding_client
    from app.core.vector_store import get_vector_store

    prior = [AIMessage(content="为您找到政策「福州市高校毕业生就业补贴」，一次性1万元。")]
    async with seeded.sessionmaker() as s:
        pol, source = await resolve_policy(
            s, "我符合吗", prior,
            get_embedding_client(), get_vector_store(),
        )
    assert pol is not None and source == "history"


async def test_resolve_policy_not_found(seeded):
    from app.core.embedding_client import get_embedding_client
    from app.core.vector_store import get_vector_store

    async with seeded.sessionmaker() as s:
        pol, source = await resolve_policy(
            s, "我符合吗", [],
            get_embedding_client(), get_vector_store(),
        )
    assert pol is None and source == "not_found"


# ============================================================
# 图端到端
# ============================================================
async def test_graph_eligibility_enterprise(seeded, agent_deps_factory):
    """企业用户 + 前端传 policy_id → 走 eligibility，mock 下产出条件对比"""
    from app.agent.graph import run_agent

    async with seeded.sessionmaker() as s:
        deps = agent_deps_factory(s)
        result = await run_agent(
            deps, seeded.enterprise_user_id, "enterprise", "s1", "我符合这条政策吗",
            target_policy_id=seeded.policy_ids[1],
        )
    assert result["intent"] == "policy_eligibility"
    assert "资格判定" in result["answer"]
    assert result["eligibility_result"]["resolved"] is True
    assert result["eligibility_result"]["policy_id"] == seeded.policy_ids[1]


async def test_graph_eligibility_individual_monkeypatch(seeded, agent_deps_factory, monkeypatch):
    """个人政策：mock 不解析 personal_requirements，monkeypatch fine_matcher 返回固定条件"""
    from app.agent.graph import run_agent
    from app.services.matcher import llm_fine_matcher as fm_mod

    fixed = [{
        "policy_id": seeded.policy_ids[0],
        "policy_title": "福州市高校毕业生就业补贴",
        "match_score": 70,
        "match_level": "中度匹配",
        "recommendation": "关注申报",
        "condition_analysis": [
            {"condition": "学历", "policy_requirement": "本科", "entity_status": "本科", "met": True, "explanation": ""},
            {"condition": "就业状态", "policy_requirement": "在职", "entity_status": "unemployed", "met": False, "explanation": "用户待业"},
            {"condition": "社保年限", "policy_requirement": "≥1年", "entity_status": "", "met": False, "explanation": "信息不足，未填写"},
        ],
        "support_summary": "一次性1万元",
        "risk_notes": [],
    }]

    async def _fake_match_batch(self, profile, policies, user_type, on_batch=None):
        return fixed

    monkeypatch.setattr(fm_mod.LLMFineMatcher, "match_batch", _fake_match_batch)

    async with seeded.sessionmaker() as s:
        deps = agent_deps_factory(s)
        result = await run_agent(
            deps, seeded.individual_user_id, "individual", "s2", "我符合这条政策吗",
            target_policy_id=seeded.policy_ids[0],
        )
    assert result["intent"] == "policy_eligibility"
    assert "✅" in result["answer"]
    assert "❌" in result["answer"] and "⚠️" in result["answer"]
    # 信息不足追问
    assert "补充" in result["answer"]


async def test_graph_eligibility_no_profile(seeded, agent_deps_factory):
    """无画像用户问 eligibility → 友好提示先建画像"""
    from app.agent.graph import run_agent
    from app.models.user import User
    from app.utils.id_gen import gen_user_id

    async with seeded.sessionmaker() as s:
        bare_uid = gen_user_id()
        s.add(User(id=bare_uid, name="光杆", user_type="individual"))
        await s.flush()
        deps = agent_deps_factory(s)
        result = await run_agent(
            deps, bare_uid, "individual", "s3", "我符合这条政策吗",
            target_policy_id=seeded.policy_ids[0],
        )
    assert result["intent"] == "policy_eligibility"
    assert "画像" in result["answer"]


async def test_graph_eligibility_policy_not_found(seeded, agent_deps_factory):
    """无 target_id + 文本无政策名 + 空历史 → 反问"""
    from app.agent.graph import run_agent

    async with seeded.sessionmaker() as s:
        deps = agent_deps_factory(s)
        result = await run_agent(
            deps, seeded.individual_user_id, "individual", "s4", "我符合吗",
        )
    assert result["intent"] == "policy_eligibility"
    assert "哪条政策" in result["answer"]
    assert result["eligibility_result"]["resolved"] is False
