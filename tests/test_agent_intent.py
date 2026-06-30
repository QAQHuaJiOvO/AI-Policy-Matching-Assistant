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


# ============================================================
# 反问句 / 多轮上下文 意图识别（修「反问句兜底 general」问题）
# ============================================================
class _FakeIntentLLM:
    """可控意图的假 LLM（duck-typed LLMClient），测试 classify_intent 的 LLM 路径。

    backend_name 非 mock → 触发真实 LLM 分支；chat_completion_json 返回构造的意图，
    并捕获入参 messages 供断言历史是否被拼进。
    """

    def __init__(self, intent: str = "general", confidence: float = 0.9):
        self.backend_name = "openai_compatible"
        self._intent = intent
        self._confidence = confidence
        self.captured_messages = None

    async def chat_completion_json(self, messages, **kwargs):
        self.captured_messages = messages
        return {"intent": self._intent, "confidence": self._confidence}


def test_rule_classify_rhetorical_question():
    """反问句不应判 general：含「吗/？」的政策类反问 → policy_qa"""
    for t in ["政策库里不是有吗", "不是有政策吗", "这个政策库里没有吗", "有吗"]:
        intent, _ = rule_classify_intent(t)
        assert intent == "policy_qa", f"failed: {t} -> {intent}"


async def test_classify_intent_llm_general_falls_back_to_rule():
    """LLM 把反问句误判 general 时，回退规则（含「吗」→policy_qa），不兜底 general"""
    llm = _FakeIntentLLM(intent="general", confidence=0.9)
    intent, conf = await classify_intent("政策库里不是有吗", llm)
    assert intent == "policy_qa"
    assert conf > 0


async def test_classify_intent_keeps_general_when_chatting():
    """LLM general 且规则也 general（纯闲聊）→ 保持 general（回退不误伤闲聊）"""
    llm = _FakeIntentLLM(intent="general", confidence=0.9)
    intent, _ = await classify_intent("你好", llm)
    assert intent == "general"


async def test_classify_intent_keeps_non_general_from_llm():
    """LLM 判非 general（policy_eligibility）→ 直接采纳，不走规则回退"""
    llm = _FakeIntentLLM(intent="policy_eligibility", confidence=0.95)
    intent, conf = await classify_intent("我符合这条政策吗", llm)
    assert intent == "policy_eligibility"
    assert conf == 0.95


async def test_classify_intent_passes_history_to_llm():
    """反问/指代句应把对话历史拼进 LLM messages，使其能结合上下文判断"""
    llm = _FakeIntentLLM(intent="policy_qa", confidence=0.8)
    await classify_intent(
        "那我能申请吗",
        llm,
        history=[
            ("user", "高新技术企业有什么补贴"),
            ("assistant", "福建省高新技术企业培育扶持办法..."),
        ],
    )
    msgs = llm.captured_messages
    assert msgs[0]["role"] == "system"
    assert "assistant" in [m["role"] for m in msgs]  # 历史被拼进
    assert msgs[-1] == {"role": "user", "content": "那我能申请吗"}


async def test_classify_intent_mock_rhetorical_not_general():
    """mock 后端反问句也走规则判 policy_qa（端到端不兜底 general）"""
    llm = get_llm_client()
    assert llm.backend_name == "mock"
    intent, _ = await classify_intent("政策库里不是有吗", llm)
    assert intent == "policy_qa"


def test_recent_history_excludes_current_message():
    """_recent_history 取真实历史，排除末尾的当前 HumanMessage"""
    from langchain_core.messages import AIMessage, HumanMessage

    from app.agent.graph import _recent_history

    state = {
        "messages": [
            HumanMessage(content="高新技术企业有什么补贴"),
            AIMessage(content="高企培育办法..."),
            HumanMessage(content="政策库里不是有吗"),  # 当前消息
        ]
    }
    hist = _recent_history(state)
    assert hist == [
        ("user", "高新技术企业有什么补贴"),
        ("assistant", "高企培育办法..."),
    ]
    assert all("政策库里不是有吗" not in c for _, c in hist)


def test_recent_history_empty_when_no_prior():
    """无历史（仅当前消息）时返回空列表，不报错"""
    from langchain_core.messages import HumanMessage

    from app.agent.graph import _recent_history

    state = {"messages": [HumanMessage(content="第一条消息")]}
    assert _recent_history(state) == []
