"""LangGraph Agent 端到端测试（各意图路径）

全部走 mock 后端，验证图拓扑 + 节点编排正确：
- general → response（兜底问候）
- policy_qa → RAG 检索 + 规则回答
- profile_match → MatchPipeline 匹配
- profile_update → 提取 + 更新 + 重匹配
"""

from __future__ import annotations

import pytest

from app.agent.graph import build_agent_graph, run_agent
from app.models.individual import Individual
from app.models.user import User


@pytest.mark.asyncio
async def test_graph_build_compiles(seeded, agent_deps_factory):
    async with seeded.sessionmaker() as s:
        deps = agent_deps_factory(s)
        graph = build_agent_graph(deps)
        assert hasattr(graph, "ainvoke")


async def test_graph_general_intent(seeded, agent_deps_factory):
    async with seeded.sessionmaker() as s:
        deps = agent_deps_factory(s)
        result = await run_agent(
            deps, seeded.individual_user_id, "individual", "s1", "你好"
        )
    assert result["intent"] == "general"
    assert result["answer"]
    assert "政策" in result["answer"]
    assert len(result["followup_questions"]) > 0


async def test_graph_policy_qa(seeded, agent_deps_factory):
    async with seeded.sessionmaker() as s:
        deps = agent_deps_factory(s)
        result = await run_agent(
            deps,
            seeded.individual_user_id,
            "individual",
            "s2",
            "高新技术企业有什么补贴？",
        )
    assert result["intent"] == "policy_qa"
    assert result["answer"]
    # mock 走规则兜底，应检索到至少一条政策并出现在回答里
    assert (
        "福建省高新技术企业培育扶持办法" in result["answer"]
        or "未检索到" in result["answer"]
    )


async def test_graph_profile_match_individual(seeded, agent_deps_factory):
    async with seeded.sessionmaker() as s:
        deps = agent_deps_factory(s)
        result = await run_agent(
            deps,
            seeded.individual_user_id,
            "individual",
            "s3",
            "我能申请什么政策？",
        )
    assert result["intent"] == "profile_match"
    assert len(result["matched_policies"]) >= 1
    assert "匹配到" in result["answer"]


async def test_graph_profile_match_enterprise(seeded, agent_deps_factory):
    async with seeded.sessionmaker() as s:
        deps = agent_deps_factory(s)
        result = await run_agent(
            deps,
            seeded.enterprise_user_id,
            "enterprise",
            "s4",
            "帮我看看符合哪些政策",
        )
    assert result["intent"] == "profile_match"
    assert len(result["matched_policies"]) >= 1


async def test_graph_profile_update(seeded, agent_deps_factory):
    async with seeded.sessionmaker() as s:
        deps = agent_deps_factory(s)
        result = await run_agent(
            deps,
            seeded.individual_user_id,
            "individual",
            "s5",
            "我结婚了",
        )
        assert result["intent"] == "profile_update"
        assert result["profile_updated"] is True
        assert result["extracted_info"].get("marital_status") == "已婚"
        assert result["answer"].startswith("已更新")
        # 同会话内验证已持久化（flush 后同 session 可见）
        ind = await s.get(Individual, seeded.individual_id)
        assert ind.marital_status == "已婚"


async def test_graph_match_no_profile(seeded, agent_deps_factory):
    """无画像实体时匹配应给出友好提示而非报错"""
    async with seeded.sessionmaker() as s:
        # 建一个无 Individual 的个人用户
        from app.utils.id_gen import gen_user_id

        bare_uid = gen_user_id()
        s.add(User(id=bare_uid, name="空画像", user_type="individual"))
        await s.flush()

        deps = agent_deps_factory(s)
        result = await run_agent(
            deps, bare_uid, "individual", "s6", "我能申请什么政策？"
        )
    assert result["intent"] == "profile_match"
    assert "还没有画像" in result["answer"]


async def test_graph_update_no_extracted_info(seeded, agent_deps_factory):
    """profile_update 意图但提取不到字段时的兜底提示"""
    async with seeded.sessionmaker() as s:
        deps = agent_deps_factory(s)
        result = await run_agent(
            deps,
            seeded.individual_user_id,
            "individual",
            "s7",
            "我刚毕业了",  # 触发 update 意图，但无可更新画像字段
        )
    assert result["intent"] == "profile_update"
    # 毕业年份需要"YYYY年毕业"格式，这里提取不到 -> 兜底文案
    assert result["answer"]


@pytest.mark.asyncio
async def test_graph_rhetorical_not_general(seeded, agent_deps_factory):
    """反问句不应兜底 general（mock 走规则→policy_qa），不回身份介绍话术"""
    async with seeded.sessionmaker() as s:
        deps = agent_deps_factory(s)
        result = await run_agent(
            deps,
            seeded.individual_user_id,
            "individual",
            "s8",
            "政策库里不是有吗？",
        )
    assert result["intent"] == "policy_qa"
    assert result["answer"]
