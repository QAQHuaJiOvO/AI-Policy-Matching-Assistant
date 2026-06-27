"""对话 Schema（模块08 LangGraph Agent）"""

from __future__ import annotations

from typing import Any, List, Optional

from pydantic import BaseModel, Field


class ChatMessageItem(BaseModel):
    """单条历史消息"""

    role: str = Field(..., description="user / assistant")
    content: str


class ChatRequest(BaseModel):
    """对话请求

    user_id 留空 = 匿名对话：不读写历史存储（多轮上下文由前端经 history 传入），
    匹配/资格类意图在无画像时降级提示。登录后建议传 session_id=user_id 以聚合历史。
    """

    user_id: Optional[str] = Field(None, description="用户ID（留空=匿名）")
    user_type: Optional[str] = Field(
        None, description="用户类型 enterprise/individual（匿名时由前端传入）"
    )
    message: str = Field(..., description="用户消息")
    session_id: Optional[str] = Field(
        None, description="会话ID，留空则自动生成（用于多轮记忆）"
    )
    history: Optional[List[ChatMessageItem]] = Field(
        None, description="匿名时前端传入的历史消息，用于维持多轮上下文"
    )
    top_k: int = Field(10, description="匹配返回数量上限")
    policy_id: Optional[str] = Field(
        None, description="前端选中的目标政策ID（单政策资格判定用）"
    )


class ChatResponse(BaseModel):
    """对话响应"""

    session_id: str
    user_id: Optional[str] = None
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
