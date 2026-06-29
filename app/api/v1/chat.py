"""对话 API（模块08 LangGraph Agent，设计 8.8）

端点：
- POST   /chat                          对话（意图路由 + RAG/匹配/画像更新）
- GET    /chat/{session_id}/history     读取会话历史
- DELETE /chat/{session_id}/history     清空会话历史
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import AgentDeps, run_agent, run_agent_stream
from app.agent.memory import get_chat_history_store
from app.api.deps import get_db, get_embedding, get_enterprise_data, get_llm, get_vectorstore
from app.api.v1._sse import format_sse
from app.models.user import User
from app.schemas.chat import (
    ChatHistoryResponse,
    ChatMessageItem,
    ChatRequest,
    ChatResponse,
)
from app.services.profile.profile_service import ProfileService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["对话"])


def _build_deps(db: AsyncSession) -> AgentDeps:
    llm = get_llm()
    embedding = get_embedding()
    store = get_vectorstore()
    data_service = get_enterprise_data()
    profile_service = ProfileService(
        db=db,
        data_service=data_service,
        embedding_client=embedding,
        vector_store=store,
    )
    return AgentDeps(
        db=db,
        llm=llm,
        embedding=embedding,
        store=store,
        profile_service=profile_service,
    )


async def _load_user(db: AsyncSession, user_id: str) -> User:
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail=f"用户不存在: {user_id}")
    return user


def _to_langchain_messages(msgs: list[dict]) -> list:
    """[{role,content}] → [HumanMessage/AIMessage]（role 取 user/assistant）"""
    from langchain_core.messages import AIMessage, HumanMessage

    out = []
    for m in msgs:
        role = m.get("role")
        content = m.get("content", "")
        if role == "user":
            out.append(HumanMessage(content=content))
        elif role == "assistant":
            out.append(AIMessage(content=content))
    return out


@dataclass
class _PreparedChat:
    """对话请求的公共准备结果（/chat 与 /chat/stream 共用）"""

    deps: AgentDeps
    session_id: str
    prior: list
    user_type: str
    is_anon: bool


async def _prepare_chat(req: ChatRequest, db: AsyncSession) -> _PreparedChat:
    """统一处理：匿名判断 / 用户加载 / 会话 ID / 多轮上下文 / 依赖构建。

    登录态读历史存储最近 8 条；匿名用前端传入 history。供同步 /chat 与流式 /chat/stream 复用。
    """
    is_anon = not req.user_id
    if is_anon:
        user_type = req.user_type or "individual"
    else:
        user = await _load_user(db, req.user_id)
        user_type = user.user_type

    session_id = req.session_id or f"sess_{uuid4().hex[:16]}"
    history_store = get_chat_history_store()

    # 多轮上下文：登录态读历史存储；匿名用前端传入 history
    prior: list = []
    if is_anon:
        prior = _to_langchain_messages([m.model_dump() for m in (req.history or [])])
    else:
        try:
            prior_msgs = await history_store.get_messages(session_id)
            # 只取最近 8 条作为上下文，控制 token
            prior = _to_langchain_messages(
                [
                    {"role": m.get("role"), "content": m.get("content", "")}
                    for m in prior_msgs[-8:]
                ]
            )
        except Exception as e:
            logger.warning("读取对话历史失败，继续无记忆: %s", e)

    deps = _build_deps(db)
    return _PreparedChat(
        deps=deps, session_id=session_id, prior=prior, user_type=user_type, is_anon=is_anon
    )


@router.post("", response_model=ChatResponse)
async def chat(
    req: ChatRequest,
    db: AsyncSession = Depends(get_db),
):
    """对话入口（同步）：LangGraph Agent 处理，一次性返回完整结果。

    user_id 留空 = 匿名：不读写历史存储（多轮上下文由前端 history 传入），
    匹配/资格类意图在无画像时由 Agent 降级提示登录。流式见 POST /chat/stream。
    """
    p = await _prepare_chat(req, db)
    try:
        result = await run_agent(
            deps=p.deps,
            user_id=req.user_id or "",  # 匿名传空：Agent 的画像类节点遇空 user_id 自动降级
            user_type=p.user_type,
            session_id=p.session_id,
            message=req.message,
            prior_messages=p.prior,
            target_policy_id=req.policy_id,
        )
    except Exception as e:
        logger.exception("Agent 执行失败")
        raise HTTPException(status_code=500, detail=f"Agent 处理失败: {e}") from e

    answer = result.get("answer", "") or "（无回复）"

    # 持久化本轮：仅登录态写存储（匿名不写，由前端 sessionStorage 自行缓存）
    if not p.is_anon:
        try:
            history_store = get_chat_history_store()
            await history_store.add_message(p.session_id, "user", req.message)
            await history_store.add_message(p.session_id, "assistant", answer)
        except Exception as e:
            logger.warning("写入对话历史失败: %s", e)

    return ChatResponse(
        session_id=p.session_id,
        user_id=req.user_id,
        user_type=p.user_type,
        intent=result.get("intent", ""),
        answer=answer,
        matched_policies=result.get("matched_policies", []),
        profile_updated=result.get("profile_updated", False),
        extracted_info=result.get("extracted_info", {}),
        followup_questions=result.get("followup_questions", []),
        eligibility_result=result.get("eligibility_result", {}),
        used_llm_backend=p.deps.llm.backend_name,
    )


@router.post("/stream")
async def chat_stream(
    req: ChatRequest,
    db: AsyncSession = Depends(get_db),
):
    """对话流式入口（SSE）：分阶段推送 + 回复逐段打字机。

    事件类型：intent / extracted / policies / eligibility / profile_updated /
    answer_delta（回复切片，逐段）/ done（完整结果）/ error / close。
    登录态在 done 前落历史；匿名由前端 sessionStorage 缓存。
    """
    p = await _prepare_chat(req, db)

    async def gen():
        try:
            async for evt in run_agent_stream(
                deps=p.deps,
                user_id=req.user_id or "",
                user_type=p.user_type,
                session_id=p.session_id,
                message=req.message,
                prior_messages=p.prior,
                target_policy_id=req.policy_id,
            ):
                yield format_sse(evt)
                evt_type = evt.get("type")
                if evt_type == "error":
                    yield format_sse({"type": "close"})
                    return
                if evt_type == "done":
                    # 登录态落历史（匿名不写，由前端 sessionStorage 缓存）
                    if not p.is_anon:
                        answer = evt.get("result", {}).get("answer", "")
                        try:
                            history_store = get_chat_history_store()
                            await history_store.add_message(p.session_id, "user", req.message)
                            await history_store.add_message(p.session_id, "assistant", answer)
                        except Exception as e:
                            logger.warning("写入对话历史失败: %s", e)
                    yield format_sse({"type": "close"})
                    return
        except Exception as e:
            logger.exception("对话流式生成失败")
            yield format_sse({"type": "error", "error": f"对话处理失败: {e}"})
            yield format_sse({"type": "close"})

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.get("/{session_id}/history", response_model=ChatHistoryResponse)
async def get_history(session_id: str):
    """读取会话历史"""
    history = get_chat_history_store()
    msgs = await history.get_messages(session_id)
    return ChatHistoryResponse(
        session_id=session_id,
        messages=[ChatMessageItem(role=m.get("role", ""), content=m.get("content", "")) for m in msgs],
    )


@router.delete("/{session_id}/history")
async def clear_history(session_id: str):
    """清空会话历史"""
    history = get_chat_history_store()
    deleted = await history.clear(session_id)
    return {"session_id": session_id, "cleared": deleted}
