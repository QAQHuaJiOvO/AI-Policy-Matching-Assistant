"""对话 API（模块08 LangGraph Agent，设计 8.8）

端点：
- POST   /chat                          对话（意图路由 + RAG/匹配/画像更新）
- GET    /chat/{session_id}/history     读取会话历史
- DELETE /chat/{session_id}/history     清空会话历史
"""

from __future__ import annotations

import logging
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import AgentDeps, run_agent
from app.agent.memory import get_chat_history_store
from app.api.deps import get_db, get_embedding, get_enterprise_data, get_llm, get_vectorstore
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


@router.post("", response_model=ChatResponse)
async def chat(
    req: ChatRequest,
    db: AsyncSession = Depends(get_db),
):
    """对话入口：LangGraph Agent 处理"""
    user = await _load_user(db, req.user_id)

    session_id = req.session_id or f"sess_{uuid4().hex[:16]}"
    history = get_chat_history_store()

    # 读历史（多轮记忆）
    prior = []
    try:
        prior_msgs = await history.get_messages(session_id)
        # 只取最近 8 条作为上下文，控制 token
        for m in prior_msgs[-8:]:
            role = m.get("role")
            content = m.get("content", "")
            if role == "user":
                from langchain_core.messages import HumanMessage
                prior.append(HumanMessage(content=content))
            elif role == "assistant":
                from langchain_core.messages import AIMessage
                prior.append(AIMessage(content=content))
    except Exception as e:
        logger.warning("读取对话历史失败，继续无记忆: %s", e)

    deps = _build_deps(db)
    try:
        result = await run_agent(
            deps=deps,
            user_id=req.user_id,
            user_type=user.user_type,
            session_id=session_id,
            message=req.message,
            prior_messages=prior,
            target_policy_id=req.policy_id,
        )
    except Exception as e:
        logger.exception("Agent 执行失败")
        raise HTTPException(status_code=500, detail=f"Agent 处理失败: {e}") from e

    answer = result.get("answer", "") or "（无回复）"

    # 持久化本轮 user + assistant 消息
    try:
        await history.add_message(session_id, "user", req.message)
        await history.add_message(session_id, "assistant", answer)
    except Exception as e:
        logger.warning("写入对话历史失败: %s", e)

    return ChatResponse(
        session_id=session_id,
        user_id=req.user_id,
        user_type=user.user_type,
        intent=result.get("intent", ""),
        answer=answer,
        matched_policies=result.get("matched_policies", []),
        profile_updated=result.get("profile_updated", False),
        extracted_info=result.get("extracted_info", {}),
        followup_questions=result.get("followup_questions", []),
        eligibility_result=result.get("eligibility_result", {}),
        used_llm_backend=deps.llm.backend_name,
    )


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
