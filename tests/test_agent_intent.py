"""意图分类测试（rule + mock llm）"""

from __future__ import annotations

from app.agent.tools import classify_intent, rule_classify_intent, INTENTS
from app.core.llm_client import get_llm_client


def test_rule_classify_general():
    assert rule_classify_intent("你好")[0] == "general"
    assert rule_classify_intent("谢谢")[0] == "general"
    assert rule_classify_intent("")[0] == "general"


def test_rule_classify_match():
    cases = [
        "我能申请什么政策？",
        "帮我看看符合哪些补贴",
        "适合我的政策有哪些",
        "能享受什么补贴",
    ]
    for t in cases:
        intent, _ = rule_classify_intent(t)
        assert intent == "profile_match", f"failed: {t} -> {intent}"


def test_rule_classify_update():
    for t in ["我刚搬到福州", "我结婚了", "公司营收到了5亿", "我研究生毕业了"]:
        assert rule_classify_intent(t)[0] == "profile_update", t


def test_rule_classify_qa():
    for t in [
        "高新技术企业有什么补贴",
        "研发费用加计扣除怎么申请",
        "这个政策的申报条件是什么",
    ]:
        assert rule_classify_intent(t)[0] == "policy_qa", t


def test_rule_intent_in_whitelist():
    for t in ["你好", "我能申请什么", "我搬家了", "怎么申请补贴", "随便说点"]:
        intent, conf = rule_classify_intent(t)
        assert intent in INTENTS
        assert 0.0 <= conf <= 1.0


async def test_classify_intent_uses_rule_when_mock():
    """mock 后端应直接走规则，返回合法意图"""
    llm = get_llm_client()
    assert llm.backend_name == "mock"
    intent, conf = await classify_intent("我能申请什么政策？", llm)
    assert intent == "profile_match"
    assert conf > 0
