"""关键词检索（_keyword_retrieve 兜底通路）单元测试

覆盖两个纯函数（不依赖 DB / API Key）：
- _tokenize_query：中文 n-gram + 拉丁整词切分
- _score_policy：按 token 长度加权的标题/标签/正文打分

背景：向量召回（Milvus）不可用时，_keyword_retrieve 是唯一召回通路。
原分词正则只按空白/标点切，对无空格中文（如「高新技术企业有哪些补贴政策」）
整句变一个长 token，匹配不到任何标题子串 → 全部得分 0 → 兜底返回无关政策
→ LLM 回「未检索到」。本组测试锁定修复后的切分与排序行为。
"""

from __future__ import annotations

import types

from app.agent.tools import _score_policy, _tokenize_query


# ============================================================
# _tokenize_query
# ============================================================
def test_tokenize_chinese_ngrams():
    """无空格中文查询能拆出有意义的 2~4 字子串"""
    tokens = _tokenize_query("高新技术企业有哪些补贴政策")
    # 这些子串应能命中标题（如「福建省高新技术企业培育扶持办法」）
    for expect in ("高新技术", "企业", "技术", "补贴", "政策"):
        assert expect in tokens, f"缺失 token: {expect}"


def test_tokenize_punctuation_split():
    """中文标点也能正确断句切分"""
    tokens = _tokenize_query("福州，补贴政策")
    for expect in ("福州", "补贴", "政策"):
        assert expect in tokens


def test_tokenize_keeps_latin_whole():
    """拉丁/数字片段保持整词（小写），不被 n-gram 拆碎"""
    tokens = _tokenize_query("API 补贴")
    assert "api" in tokens          # 整词，已小写
    assert "补贴" in tokens         # 中文 n-gram
    assert "ap" not in tokens       # 不应拆成 2-gram
    assert "pi" not in tokens


def test_tokenize_drops_single_char():
    """单字符（无区分度）不产出 token"""
    assert _tokenize_query("我 a") == set()
    assert _tokenize_query("") == set()
    assert _tokenize_query("高") == set()


def test_tokenize_mixed_cn_en():
    """中英混排：中文走 n-gram、英文走整词，互不干扰"""
    tokens = _tokenize_query("新能源企业 ESG 补贴")
    assert "新能源" in tokens       # 3-gram
    assert "企业" in tokens
    assert "补贴" in tokens
    assert "esg" in tokens          # 整词小写


# ============================================================
# _score_policy（用 SimpleNamespace 造假政策，无需 ORM/DB）
# ============================================================
def test_score_policy_ranks_relevant_top():
    """对「高新技术企业」类查询，高企政策得分严格高于无关政策"""
    high_tech = types.SimpleNamespace(
        title="福建省高新技术企业培育扶持办法",
        tags=["高新技术企业", "研发"],
        content_text="对高新技术企业的研发费用给予补贴。",
    )
    generic = types.SimpleNamespace(
        title="福建省就业创业补贴办法",
        tags=["就业"],
        content_text="鼓励就业创业。",
    )
    tokens = _tokenize_query("高新技术企业有哪些补贴政策")
    assert _score_policy(high_tech, tokens) > _score_policy(generic, tokens)


def test_score_policy_zero_when_no_overlap():
    """token 与政策完全无重叠时得 0"""
    pol = types.SimpleNamespace(
        title="福建省海洋渔业发展办法",
        tags=["渔业"],
        content_text="关于海洋渔业。",
    )
    tokens = _tokenize_query("高新技术企业补贴")
    assert _score_policy(pol, tokens) == 0


def test_score_policy_long_token_weights_more():
    """长 token（4 字）权重高于短 token（2 字）：标题命中分别 +4 / +2"""
    # 只放一个 4 字 token 与一个 2 字 token，构造互斥命中
    only_long = types.SimpleNamespace(title="高新技术", tags=[], content_text="")
    only_short = types.SimpleNamespace(title="企业", tags=[], content_text="")
    tokens = {"高新技术", "企业"}
    # only_long 只命中「高新技术」(+4)；only_short 只命中「企业」(+2)
    assert _score_policy(only_long, tokens) == 4
    assert _score_policy(only_short, tokens) == 2
