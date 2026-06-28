"""匹配质量相关纯函数测试：可匹配过滤 + 同源政策相似度去重。

不依赖 DB/LLM，直接构造 Policy 对象 / ranked dict 验证两个新逻辑。
"""

from __future__ import annotations

from app.models.policy import Policy
from app.services.matcher.match_pipeline import (
    MatchPipeline,
    _is_actionable_policy,
)


# ============================================================
# _is_actionable_policy：可匹配过滤
# ============================================================


def test_actionable_filters_pending_parse():
    """未拆解（pending_parse）→ 不可匹配（条件全空会误放行）。"""
    p = Policy(
        policy_id="p1",
        title="关于警惕诈骗的声明",
        parse_status="pending_parse",
        policy_types=["住房保障"],
        parse_result={"support_content": {"type": "租房补贴"}},
    )
    assert _is_actionable_policy(p) is False


def test_actionable_keeps_parsed_with_policy_types():
    """已拆解 + 有 policy_types → 可匹配。"""
    p = Policy(
        policy_id="p1",
        title="福建省新就业人员租房补贴",
        parse_status="parsed",
        policy_types=["住房保障"],
        parse_result={},
    )
    assert _is_actionable_policy(p) is True


def test_actionable_keeps_parsed_with_support_type_only():
    """已拆解、policy_types 空但 support_content.type 非空 → 可匹配。"""
    p = Policy(
        policy_id="p1",
        title="某租房补贴",
        parse_status="parsed",
        policy_types=None,
        parse_result={"support_content": {"type": "租房补贴"}},
    )
    assert _is_actionable_policy(p) is True


def test_actionable_filters_parsed_without_support():
    """已拆解但既无 policy_types 也无 support_type（纯公告）→ 不可匹配。"""
    p = Policy(
        policy_id="p1",
        title="某通知",
        parse_status="parsed",
        policy_types=None,
        parse_result={"support_content": {"type": None}},
    )
    assert _is_actionable_policy(p) is False


# ============================================================
# _dedup_similar_policies：相似度去重
# ============================================================


def test_dedup_merges_notice_and_interp_differing_by_suffix():
    """原文通知 vs 政策解读，仅差「措施」等细微用词 → 合并为一条，留原文高分。"""
    ranked = [
        {
            "policy_title": "福建省人力资源和社会保障厅 福建省财政厅 国家税务总局福建省税务局关于落实失业保险稳岗惠民政策措施的通知",
            "match_score": 98,
        },
        {
            "policy_title": "《福建省人力资源和社会保障厅 福建省财政厅 国家税务总局福建省税务局关于落实失业保险稳岗惠民政策的通知》政策解读",
            "match_score": 95,
        },
    ]
    out = MatchPipeline._dedup_similar_policies(ranked)
    assert len(out) == 1
    assert out[0]["match_score"] == 98  # 留原文（非解读）且分数高者


def test_dedup_keeps_distinct_policies():
    """核心不同的两条（警示公告 vs 租房补贴）→ 各保留。"""
    ranked = [
        {"policy_title": "关于警惕仿冒网站实施诈骗的声明", "match_score": 100},
        {"policy_title": "福建省新就业人员租房补贴", "match_score": 95},
    ]
    out = MatchPipeline._dedup_similar_policies(ranked)
    assert len(out) == 2


def test_dedup_prefers_original_when_interp_scores_higher():
    """同组里解读分数更高，仍应留原文（非解读优先于分数）。"""
    ranked = [
        {"policy_title": "关于落实某惠民政策的通知", "match_score": 80},
        {"policy_title": "《关于落实某惠民政策的通知》政策解读", "match_score": 95},
    ]
    out = MatchPipeline._dedup_similar_policies(ranked)
    assert len(out) == 1
    assert "解读" not in out[0]["policy_title"]


def test_dedup_no_false_merge_for_unrelated_same_dept():
    """同部门前缀但主题不同的两条 → 不误并。"""
    ranked = [
        {"policy_title": "福建省人社厅关于落实失业保险政策的通知", "match_score": 90},
        {"policy_title": "福建省人社厅关于做好高校毕业生就业创业工作的通知", "match_score": 88},
    ]
    out = MatchPipeline._dedup_similar_policies(ranked)
    assert len(out) == 2


def test_dedup_merges_interp_short_title_into_long_original():
    """解读版短标题（「XX实施办法政策解读」）含于原文长标题（「…关于印发XX实施办法的通知」）→ 合并留原文。"""
    ranked = [
        {
            "policy_title": "龙岩市人力资源和社会保障局 龙岩市财政局关于印发《龙岩市就业补助资金使用管理实施办法》的通知",
            "match_score": 40,
        },
        {
            "policy_title": "龙岩市就业补助资金使用管理实施办法政策解读",
            "match_score": 35,
        },
    ]
    out = MatchPipeline._dedup_similar_policies(ranked)
    assert len(out) == 1
    assert out[0]["match_score"] == 40  # 留原文（非解读）
