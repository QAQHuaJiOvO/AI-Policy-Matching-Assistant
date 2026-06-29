"""LLM 客户端单元测试

覆盖：
- _strip_thinking / _parse_json 剥离 <think> 的纯函数行为（不依赖 API Key）
- chat_completion_json 是否把 enable_thinking 经 extra_body 透传（用假 client
  捕获 kwargs，绕开 settings.llm_available 校验）
"""

from __future__ import annotations

import types

import pytest

from app.core.exceptions import LLMError
from app.core.llm_client import OpenAICompatibleClient


# ============================================================
# 辅助：构造一个「不经过 __init__」的 client（避免要求 LLM_API_KEY）
# ============================================================
class _FakeCompletions:
    """假 completions.create：记录每次调用的 kwargs，返回固定 JSON 响应。

    fail_first=True 时首次调用抛 400 类错误，用于验证降级重试路径。
    """

    def __init__(self, fail_first: bool = False):
        self.calls: list[dict] = []
        self._fail_first = fail_first

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if self._fail_first and len(self.calls) == 1:
            raise Exception("400 response_format not supported")
        return types.SimpleNamespace(
            choices=[
                types.SimpleNamespace(
                    message=types.SimpleNamespace(content='{"ok": true}')
                )
            ]
        )


def _make_client(
    fail_first: bool = False,
) -> tuple[OpenAICompatibleClient, _FakeCompletions]:
    """绕过 __init__（避开 LLM_API_KEY 校验），注入假 client"""
    completions = _FakeCompletions(fail_first=fail_first)
    c = OpenAICompatibleClient.__new__(OpenAICompatibleClient)
    c.client = types.SimpleNamespace(
        chat=types.SimpleNamespace(completions=completions)
    )
    c.model = "qwen3.6-plus"
    return c, completions


# ============================================================
# 1) _strip_thinking 纯函数
# ============================================================
def test_strip_closed_think_block():
    """闭合 <think>...</think> 被整段删除，含 think 内的 { 陷阱"""
    s = '<think>这里有 { 陷阱 }</think>{"real": 1}'
    assert OpenAICompatibleClient._strip_thinking(s) == '{"real": 1}'


def test_strip_multiple_think_blocks():
    """多个 think 块全部剥离"""
    s = '<think>a</think>前缀<think>b { }</think>后缀'
    assert OpenAICompatibleClient._strip_thinking(s) == "前缀后缀"


def test_strip_unclosed_start_tag():
    """未闭合起始 <think>（流式截断）：删除从 <think> 到结尾"""
    s = '正常文本 <think>未完成的思考 { "x": 1 }'
    assert OpenAICompatibleClient._strip_thinking(s) == "正常文本"


def test_strip_unclosed_end_tag():
    """未闭合结束 </think>（开头截断）：删除到 </think>"""
    s = '残留思考... </think>{"ok": true}'
    assert OpenAICompatibleClient._strip_thinking(s) == '{"ok": true}'


def test_strip_no_think_passthrough():
    """无 think 块时原样返回"""
    assert OpenAICompatibleClient._strip_thinking('{"a": 1}') == '{"a": 1}'


def test_strip_multiline_think_with_braces():
    """think 块跨行且内含花括号 JSON 片段"""
    s = '<think>\n我要算 {"trap": true}\n</think>\n{"answer": 42}'
    assert OpenAICompatibleClient._strip_thinking(s) == '{"answer": 42}'


# ============================================================
# 2) _parse_json 端到端（含 think 污染）
# ============================================================
def test_parse_json_with_think_prefix():
    """think 块在前 + 真实 JSON 在后：解析为真实 JSON，而非被 find('{') 命中 think 内的 {"""
    content = '<think>{"trap": "should_be_ignored"}</think>{"real": {"score": 90}}'
    assert OpenAICompatibleClient._parse_json(content) == {"real": {"score": 90}}


def test_parse_json_pure():
    """干净 JSON 直接解析（含首尾空白）"""
    assert OpenAICompatibleClient._parse_json('  {"a": 1}  ') == {"a": 1}


def test_parse_json_think_no_real_json_raises():
    """只有 think 块、无有效 JSON → LLMError"""
    with pytest.raises(LLMError):
        OpenAICompatibleClient._parse_json("<think>纯思考没结论</think>")


# ============================================================
# 3) chat_completion_json 透传 enable_thinking
# ============================================================
async def test_chat_completion_json_passes_enable_thinking_false(monkeypatch):
    """settings.LLM_ENABLE_THINKING=False → extra_body.enable_thinking=False 被透传"""
    monkeypatch.setattr("app.core.llm_client.settings.LLM_ENABLE_THINKING", False)
    c, completions = _make_client()
    out = await c.chat_completion_json([{"role": "user", "content": "hi"}])
    assert out == {"ok": True}
    kw = completions.calls[0]
    assert kw["extra_body"] == {"enable_thinking": False}
    assert kw["response_format"] == {"type": "json_object"}
    assert kw["model"] == "qwen3.6-plus"


async def test_chat_completion_json_passes_enable_thinking_true(monkeypatch):
    """settings.LLM_ENABLE_THINKING=True → extra_body.enable_thinking=True"""
    monkeypatch.setattr("app.core.llm_client.settings.LLM_ENABLE_THINKING", True)
    c, completions = _make_client()
    await c.chat_completion_json([{"role": "user", "content": "hi"}])
    assert completions.calls[0]["extra_body"] == {"enable_thinking": True}


async def test_chat_completion_json_fallback_still_carries_enable_thinking(monkeypatch):
    """主调用抛 400 类错误 → 降级调用仍带 extra_body，且不带 response_format"""
    monkeypatch.setattr("app.core.llm_client.settings.LLM_ENABLE_THINKING", False)
    c, completions = _make_client(fail_first=True)
    out = await c.chat_completion_json([{"role": "user", "content": "hi"}])
    assert out == {"ok": True}
    assert len(completions.calls) == 2
    # 主调用：带 response_format + extra_body
    assert completions.calls[0]["response_format"] == {"type": "json_object"}
    assert completions.calls[0]["extra_body"] == {"enable_thinking": False}
    # 降级调用：无 response_format，但 extra_body 仍在
    assert "response_format" not in completions.calls[1]
    assert completions.calls[1]["extra_body"] == {"enable_thinking": False}
