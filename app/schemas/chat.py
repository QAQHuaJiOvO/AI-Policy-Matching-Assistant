"""对话 Schema（模块08 LangGraph Agent）"""

from __future__ import annotations

from typing import Any, List, Optional

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """对话请求"""

    user_id: str = Field(..., description="用户ID")
    message: str = Field(..., description="用户消息")
    session_id: Optional[str] = Field(
        None, description="会话ID，留空则自动生成（用于多轮记忆）"
    )
    top_k: int = Field(10, description="匹配返回数量上限")
    policy_id: Optional[str] = Field(
        None, description="前端选中的目标政策ID（单政策资格判定用）"
    )


class ChatMessageItem(BaseModel):
    """单条历史消息"""

    role: str = Field(..., description="user / assistant")
    content: str


class ChatResponse(BaseModel):
    """对话响应"""

    session_id: str
    user_id: str
    user_type: str
    intent: str = ""
    answer: str = ""
    matched_policies: List[dict[str, Any]] = Field(default_factory=list)
    profile_updated: bool = False
    extracted_info: dict[str, Any] = Field(default_factory=dict)
    followup_questions: List[str] = Field(default_factory=list)
    eligibility_result: dict[str, Any] = Field(
        default_factory=dict, description="单政策资格判定结构化结果"
    )
    used_llm_backend: str = ""


class ChatHistoryResponse(BaseModel):
    """对话历史"""

    session_id: str
    messages: List[ChatMessageItem] = Field(default_factory=list)
