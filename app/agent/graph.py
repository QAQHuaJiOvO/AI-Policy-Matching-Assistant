"""LangGraph 状态图构建（设计 8.7）

6 个节点：intent_router → {policy_qa | profile_match | profile_extractor} → ... → response
- profile_update 路径：intent_router → profile_extractor → profile_update → response
- 节点以闭包绑定每请求依赖（AgentDeps），避免全局可变状态。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, AsyncIterator, Optional

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.prompts import QA_PROMPT
from app.agent.state import AgentState
from app.agent.tools import (
    classify_intent,
    extract_profile,
    format_eligibility_report,
    format_match_results,
    generate_eligibility_suggestions,
    generate_followups,
    resolve_policy,
    retrieve_policies,
    resolve_entity,
)
from app.config import settings
from app.core.embedding_client import EmbeddingClient
from app.core.llm_client import LLMClient
from app.core.redis_client import cache_json_get, cache_json_set
from app.core.vector_store import VectorStore
from app.models.policy import Policy
from app.services.matcher.match_pipeline import MatchPipeline
from app.services.profile.profile_service import ProfileService
from app.services.profile.profile_vectorizer import ProfileVectorizer

logger = logging.getLogger(__name__)


def _profile_fingerprint(clean_profile: dict[str, Any]) -> str:
    """画像指纹（资格判定缓存 key 用）：清洗后 profile 稳定序列化 → sha256 前 16 位。

    指纹一致 ⇔ 发给 LLM 的画像输入一致，故可安全用作缓存 key；
    画像关键字段变化 → 指纹变化 → 缓存自动失效。
    """
    payload = json.dumps(clean_profile, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


@dataclass
class AgentDeps:
    """每请求依赖容器（节点闭包捕获）"""

    db: AsyncSession
    llm: LLMClient
    embedding: EmbeddingClient
    store: VectorStore
    profile_service: ProfileService


def _last_human_text(state: dict[str, Any]) -> str:
    """取最近一条 HumanMessage 文本"""
    for msg in reversed(state.get("messages") or []):
        if isinstance(msg, HumanMessage):
            return str(msg.content)
    # 兜底：取最后一条消息
    msgs = state.get("messages") or []
    return str(msgs[-1].content) if msgs else ""


def _recent_history(
    state: dict[str, Any], max_turns: int = 6
) -> list[tuple[str, str]]:
    """取最近几轮对话历史（不含当前 HumanMessage），供意图分类参考上下文。

    反问/省略/指代句（「政策库里不是有吗」「那我能申请吗」「这条呢」）单看一句无法
    判意图，需结合上文。返回 [(role, content), ...]，role ∈ {"user","assistant"}。
    末尾的当前用户消息由 classify_intent 单独传入，这里只给真实历史。
    """
    msgs = state.get("messages") or []
    prior = msgs[:-1] if msgs else []  # 排除最后一条（当前 HumanMessage）
    out: list[tuple[str, str]] = []
    for msg in prior:
        content = str(getattr(msg, "content", "") or "").strip()
        if not content:
            continue
        if isinstance(msg, HumanMessage):
            out.append(("user", content))
        elif isinstance(msg, AIMessage):
            out.append(("assistant", content))
    return out[-max_turns:]


async def _generate_qa_answer(
    llm: LLMClient, query: str, policies: list[Policy]
) -> str:
    """政策问答回答：真实 LLM 优先，失败/mock 时规则兜底"""
    context = _build_qa_context(policies)

    if llm.backend_name != "mock":
        try:
            res = await llm.chat_completion_json(
                messages=[
                    {"role": "system", "content": QA_PROMPT},
                    {
                        "role": "user",
                        "content": f"用户问题：{query}\n\n政策资料：\n{context}",
                    },
                ],
                temperature=0.3,
                max_tokens=1024,
            )
            ans = res.get("answer") or res.get("text") or res.get("content")
            if ans:
                return str(ans)
        except Exception as e:
            logger.warning("QA LLM 调用失败，规则兜底: %s", e)

    # 规则兜底
    if not policies:
        return (
            "目前未检索到与您问题相关的政策。可以换个关键词，"
            "或直接告诉我您的情况，我帮您匹配适合的政策。"
        )
    lines = ["根据检索到的政策，为您整理如下："]
    for i, p in enumerate(policies[:5], 1):
        summary = ProfileVectorizer._build_policy_summary(p)
        lines.append(f"{i}. {p.title}\n   {summary}")
    lines.append("\n如需了解申报流程或是否符合条件，请告诉我。")
    return "\n".join(lines)


def _build_qa_context(policies: list[Policy]) -> str:
    if not policies:
        return "（未检索到相关政策）"
    blocks = []
    for i, p in enumerate(policies, 1):
        summary = ProfileVectorizer._build_policy_summary(p)
        dept = p.department or "未知部门"
        blocks.append(
            f"[{i}] 政策ID: {p.policy_id}\n标题: {p.title}\n发文: {dept}\n摘要: {summary}"
        )
    return "\n\n".join(blocks)


def _general_answer(state: dict[str, Any]) -> str:
    """general 意图兜底回复"""
    text = _last_human_text(state)
    if any(g in text for g in ("你好", "您好", "hi", "hello", "在吗")):
        return (
            "您好！我是福建省政策匹配助手。\n"
            "我可以帮您：查询政策内容、匹配您能申请的补贴、更新您的画像信息。\n"
            "试试问：「我能申请什么政策？」或「高新技术企业有什么补贴？」"
        )
    if any(g in text for g in ("谢谢", "感谢")):
        return "不客气！还有其它政策问题随时问我。"
    return (
        "我是福建省政策匹配助手，可以帮您查询政策、匹配补贴。\n"
        "您可以问：「我能申请什么政策？」「研发费用加计扣除怎么申请？」"
    )


def build_agent_graph(deps: AgentDeps):
    """构建编译后的 Agent 状态图"""

    # ---- 节点闭包 ----
    async def intent_router(state: AgentState) -> dict:
        # 前端显式选中政策 → 必为单政策资格判定，短路 LLM 分类（更可靠、省一次调用）
        if state.get("target_policy_id"):
            logger.info("意图识别: policy_eligibility (前端已选中政策，短路)")
            return {"intent": "policy_eligibility", "intent_confidence": 1.0}
        text = _last_human_text(state)
        history = _recent_history(state)
        intent, conf = await classify_intent(text, deps.llm, history=history)
        logger.info("意图识别: %s (conf=%.2f)", intent, conf)
        return {"intent": intent, "intent_confidence": conf}

    async def profile_extractor(state: AgentState) -> dict:
        text = _last_human_text(state)
        extracted = await extract_profile(text, state["user_type"], deps.llm)
        logger.info("信息提取: %s", extracted)
        return {"extracted_info": extracted}

    async def policy_qa(state: AgentState) -> dict:
        text = _last_human_text(state)
        policies = await retrieve_policies(
            deps.db, text, deps.embedding, deps.store, top_k=5
        )
        answer = await _generate_qa_answer(deps.llm, text, policies)
        return {"answer": answer, "messages": [AIMessage(content=answer)]}

    async def profile_match(state: AgentState) -> dict:
        user_id = state["user_id"]
        user_type = state["user_type"]
        _, entity, _ = await resolve_entity(deps.db, user_id)
        if entity is None:
            answer = (
                "您还没有画像档案，暂时无法匹配。\n"
                "请先告诉我您的基本情况（如地域、行业/学历、收入等），"
                "我会帮您建立画像并匹配政策。"
            )
            return {"answer": answer, "messages": [AIMessage(content=answer)]}

        pipeline = MatchPipeline(
            db=deps.db,
            llm_client=deps.llm,
            embedding_client=deps.embedding,
            vector_store=deps.store,
        )
        try:
            result = await pipeline.match_by_user_id(user_id, top_k=10)
        except Exception as e:
            logger.warning("匹配失败: %s", e)
            result = {"total": 0, "items": [], "suggestions": []}
        text = format_match_results(result, user_type)
        return {
            "matched_policies": result.get("items", []),
            "answer": text,
            "messages": [AIMessage(content=text)],
        }

    async def profile_update(state: AgentState) -> dict:
        extracted = state.get("extracted_info") or {}
        user_id = state["user_id"]
        user_type = state["user_type"]
        _, entity, entity_id = await resolve_entity(deps.db, user_id)

        if entity is None or entity_id is None:
            answer = (
                "您还没有画像档案，无法更新。\n"
                "请先通过「添加个人/企业」建立画像。"
            )
            return {"answer": answer, "messages": [AIMessage(content=answer)]}

        if not extracted:
            answer = (
                "没有从您的话里识别到可更新的画像字段。\n"
                "可以更具体些吗？例如「我刚搬到福州、月薪 6000、租房住」。"
            )
            return {"answer": answer, "messages": [AIMessage(content=answer)]}

        updated = False
        try:
            if user_type == "enterprise":
                await deps.profile_service.update_enterprise(entity_id, extracted)
            else:
                await deps.profile_service.update_individual(entity_id, extracted)
            updated = True
        except Exception as e:
            logger.warning("画像更新失败: %s", e)

        # 更新后重新匹配
        pipeline = MatchPipeline(
            db=deps.db,
            llm_client=deps.llm,
            embedding_client=deps.embedding,
            vector_store=deps.store,
        )
        match_ok = False
        try:
            result = await pipeline.match_by_user_id(user_id, top_k=10)
            match_ok = True
        except Exception as e:
            logger.warning("更新后匹配失败: %s", e)
            result = {"total": 0, "items": [], "suggestions": []}

        # 画像更新且重匹配成功 → 把新一批结果落库（删旧插新），供
        # GET /match/user/{id} 秒回最新结果。仅 flush，commit 交给 get_db。
        # 匹配失败时不清空老结果（保留上一批），落库失败不影响本次对话。
        if updated and match_ok:
            try:
                await pipeline.persist_results(
                    db=deps.db,
                    user_id=user_id,
                    user_type=user_type,
                    entity_id=entity_id,
                    items=result.get("items", []),
                )
            except Exception as e:
                logger.warning("画像更新后落库失败（不影响对话）: %s", e)

        prefix = "已更新您的信息。\n\n" if updated else "信息更新未完全成功。\n\n"
        text = prefix + format_match_results(result, user_type)
        return {
            "profile_updated": updated,
            "matched_policies": result.get("items", []),
            "answer": text,
            "messages": [AIMessage(content=text)],
        }

    async def policy_eligibility(state: AgentState) -> dict:
        """单政策资格判定：定位政策 → 取画像 → 单条精细匹配 → 渲染对比报告"""
        text = _last_human_text(state)

        # 1. 三路定位目标政策（前端ID > 问题抓名 > 对话历史）
        policy, source = await resolve_policy(
            deps.db,
            text,
            state.get("messages") or [],
            deps.embedding,
            deps.store,
            target_policy_id=state.get("target_policy_id"),
        )
        if policy is None:
            answer = (
                "您指的是哪条政策呢？请告诉我政策名称，"
                "或在「政策库」打开该政策后点「问我符不符合」。"
            )
            return {
                "answer": answer,
                "messages": [AIMessage(content=answer)],
                "eligibility_result": {"resolved": False, "source": "not_found"},
            }

        # 2. 取画像
        user_id = state["user_id"]
        user_type = state["user_type"]
        _, entity, _ = await resolve_entity(deps.db, user_id)
        if entity is None:
            answer = (
                "您还没有画像档案，无法做资格判定。"
                "请先告诉我您的基本情况（地域/学历/就业等），建立画像后再问。"
            )
            return {"answer": answer, "messages": [AIMessage(content=answer)]}

        # 3. 画像转 dict（复用 MatchPipeline 私有方法）
        pipeline = MatchPipeline(
            db=deps.db,
            llm_client=deps.llm,
            embedding_client=deps.embedding,
            vector_store=deps.store,
        )
        profile = (
            pipeline._enterprise_to_dict(entity)
            if user_type == "enterprise"
            else pipeline._individual_to_dict(entity)
        )

        # 4. 单条精细匹配（直接调 fine_matcher，绕开召回流水线，确保目标政策被判定）
        policies_data = [
            {
                "policy_id": policy.policy_id,
                "title": policy.title,
                "parse_result": policy.parse_result,
                "expiry_date": policy.expiry_date,
                "department": policy.department,
            }
        ]

        # 4a. 结果缓存：同一画像+同一政策在 TTL 内复用首次判定，规避 LLM 随机性导致
        # 「问两次结论不一致」（如就业状态一次✅一次❌）。画像关键字段变化→指纹变→自动失效。
        # Redis 不可用时 cache_json_get 返 None，退化为每次重算（即现状），不阻塞。
        profile_fp = _profile_fingerprint(
            pipeline.fine_matcher._clean_profile(profile, user_type)
        )
        cache_key = f"eligibility:{user_type}:{policy.policy_id}:{profile_fp}"
        cached = await cache_json_get(cache_key)

        if isinstance(cached, dict) and cached.get("item"):
            # 命中：跳过两次 LLM 调用，复用首次的 item + suggestions
            item = cached["item"]
            suggestions = cached.get("suggestions") or {}
            logger.info("资格判定命中缓存: %s", cache_key)
        else:
            items = await pipeline.fine_matcher.match_batch(
                profile, policies_data, user_type
            )
            item = items[0] if items else {}
            # 5. 改进建议（mock 下返回空，真实 LLM 调一次）
            suggestions = await generate_eligibility_suggestions(
                deps.llm, item, profile, user_type, policy.title
            )
            # 只缓存 LLM 决定的随机部分（item 核心 + suggestions）；元数据下面每次实时补，
            # 保证 days_remaining 按当天刷新，不被缓存冻结。
            await cache_json_set(
                cache_key,
                {"item": item, "suggestions": suggestions},
                ttl_seconds=settings.ELIGIBILITY_CACHE_TTL,
            )

        # 补元数据（仿 match_pipeline；命中缓存也照常补，days_remaining 按当天刷新）
        item.setdefault("policy_id", policy.policy_id)
        item["policy_title"] = policy.title
        item["application_deadline"] = policy.expiry_date
        item["department"] = policy.department or ""
        days_remaining = None
        if policy.expiry_date:
            delta = (policy.expiry_date - date.today()).days
            days_remaining = max(0, delta) if delta >= 0 else 0
        item["days_remaining"] = days_remaining

        # 6. 渲染报告（含信息不足追问）
        answer = format_eligibility_report(item, policy.title, user_type, suggestions, source)

        return {
            "answer": answer,
            "messages": [AIMessage(content=answer)],
            "matched_policies": [item],
            "eligibility_result": {
                "resolved": True,
                "source": source,
                "policy_id": policy.policy_id,
                "policy_title": policy.title,
                "match_score": item.get("match_score", 0),
                "condition_analysis": item.get("condition_analysis", []),
            },
        }

    async def response(state: AgentState) -> dict:
        followups = generate_followups(
            state.get("intent", "general"),
            state.get("matched_policies") or [],
            state.get("user_type", "individual"),
        )
        updates: dict[str, Any] = {"followup_questions": followups}
        if not state.get("answer"):
            answer = _general_answer(state)
            updates["answer"] = answer
            updates["messages"] = [AIMessage(content=answer)]
        return updates

    # ---- 路由 ----
    def route_by_intent(state: AgentState) -> str:
        intent = state.get("intent", "general")
        if intent == "policy_qa":
            return "policy_qa"
        if intent == "profile_match":
            return "profile_match"
        if intent == "policy_eligibility":
            return "policy_eligibility"
        if intent == "profile_update":
            return "profile_extractor"
        return "response"

    # ---- 构图 ----
    graph = StateGraph(AgentState)
    graph.add_node("intent_router", intent_router)
    graph.add_node("profile_extractor", profile_extractor)
    graph.add_node("policy_qa", policy_qa)
    graph.add_node("profile_match", profile_match)
    graph.add_node("policy_eligibility", policy_eligibility)
    graph.add_node("profile_update", profile_update)
    graph.add_node("response", response)

    graph.set_entry_point("intent_router")
    graph.add_conditional_edges(
        "intent_router",
        route_by_intent,
        {
            "policy_qa": "policy_qa",
            "profile_match": "profile_match",
            "policy_eligibility": "policy_eligibility",
            "profile_extractor": "profile_extractor",
            "response": "response",
        },
    )
    graph.add_edge("profile_extractor", "profile_update")
    graph.add_edge("policy_qa", "response")
    graph.add_edge("profile_match", "response")
    graph.add_edge("policy_eligibility", "response")
    graph.add_edge("profile_update", "response")
    graph.add_edge("response", END)

    return graph.compile()


def _initial_state(
    user_id: str,
    user_type: str,
    session_id: str,
    message: str,
    prior_messages: Optional[list] = None,
    target_policy_id: Optional[str] = None,
) -> dict[str, Any]:
    """构造图初始状态"""
    msgs: list = list(prior_messages or [])
    msgs.append(HumanMessage(content=message))
    return {
        "messages": msgs,
        "user_id": user_id,
        "user_type": user_type,
        "session_id": session_id,
        "intent": "",
        "intent_confidence": 0.0,
        "extracted_info": {},
        "matched_policies": [],
        "profile_updated": False,
        "answer": "",
        "followup_questions": [],
        "target_policy_id": target_policy_id,
        "eligibility_result": {},
    }


async def run_agent(
    deps: AgentDeps,
    user_id: str,
    user_type: str,
    session_id: str,
    message: str,
    prior_messages: Optional[list] = None,
    target_policy_id: Optional[str] = None,
) -> dict[str, Any]:
    """构建图并执行一次对话，返回最终 state"""
    graph = build_agent_graph(deps)
    state = _initial_state(
        user_id, user_type, session_id, message, prior_messages, target_policy_id
    )
    result = await graph.ainvoke(state)
    return result


def _split_text(text: str, max_len: int = 24) -> list[str]:
    """把回复文本切成小段（打字机流式用）。

    按句末标点（。！？；）切分并把标点留在段尾（换行/空格原样留在段内，
    保证切片拼回 == 原文，打字机逐段累加无损）；超长段再按 max_len 硬切。
    空文本返回空列表。
    """
    if not text:
        return []
    # lookbehind 在句末标点后切；不把 \n 当切分符，避免换行被单独切出后丢失
    raw = re.split(r"(?<=[。！？；])", text)
    out: list[str] = []
    for seg in raw:
        if not seg:  # 仅跳过空串，保留换行/空格
            continue
        while len(seg) > max_len:
            out.append(seg[:max_len])
            seg = seg[max_len:]
        if seg:
            out.append(seg)
    return out


async def run_agent_stream(
    deps: AgentDeps,
    user_id: str,
    user_type: str,
    session_id: str,
    message: str,
    prior_messages: Optional[list] = None,
    target_policy_id: Optional[str] = None,
) -> AsyncIterator[dict[str, Any]]:
    """流式执行一次对话，按阶段 yield SSE 事件 dict（供 /chat/stream 包成 SSE）。

    阶段事件由 graph.astream(stream_mode="updates") 逐节点产出：
    intent / extracted / policies / eligibility / profile_updated。
    遍历结束后把最终 answer 切片逐段 yield answer_delta（打字机），再 yield done。
    任意节点抛错则 yield error 并结束。

    注意：answer 切片发生在整图跑完之后（拿到完整文本再切），非 token 级流式；
    LLM 仍为同步调用，故 Mock 后端同样可流式、可测。
    """
    graph = build_agent_graph(deps)
    state = _initial_state(
        user_id, user_type, session_id, message, prior_messages, target_policy_id
    )

    final_state: dict[str, Any] = dict(state)
    try:
        async for chunk in graph.astream(state, stream_mode="updates"):
            # chunk 形如 {node_name: {该节点 return 的 state 增量}}
            for delta in chunk.values():
                if not isinstance(delta, dict):
                    continue
                final_state.update(delta)
                if "intent" in delta:
                    yield {
                        "type": "intent",
                        "intent": delta.get("intent", ""),
                        "confidence": delta.get("intent_confidence", 0.0),
                    }
                if delta.get("extracted_info"):
                    yield {"type": "extracted", "info": delta["extracted_info"]}
                if delta.get("matched_policies"):
                    yield {"type": "policies", "items": delta["matched_policies"]}
                if delta.get("eligibility_result"):
                    yield {"type": "eligibility", "result": delta["eligibility_result"]}
                if "profile_updated" in delta:
                    yield {
                        "type": "profile_updated",
                        "updated": bool(delta.get("profile_updated")),
                    }
    except Exception as e:
        logger.exception("Agent 流式执行失败")
        yield {"type": "error", "error": f"Agent 处理失败: {e}"}
        return

    answer = final_state.get("answer", "") or "（无回复）"
    for piece in _split_text(answer):
        yield {"type": "answer_delta", "content": piece}

    yield {
        "type": "done",
        "result": {
            "session_id": session_id,
            "user_id": user_id or None,
            "user_type": user_type,
            "intent": final_state.get("intent", ""),
            "answer": answer,
            "matched_policies": final_state.get("matched_policies", []),
            "profile_updated": final_state.get("profile_updated", False),
            "extracted_info": final_state.get("extracted_info", {}),
            "followup_questions": final_state.get("followup_questions", []),
            "eligibility_result": final_state.get("eligibility_result", {}),
            "used_llm_backend": deps.llm.backend_name,
        },
    }
