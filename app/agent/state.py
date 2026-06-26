"""Agent 全局状态定义（设计 8.3）"""

from __future__ import annotations

from typing import Annotated, Any, Optional, TypedDict

from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    """LangGraph 状态

    messages 使用 add_messages reducer：节点返回 {"messages": [msg]} 时自动追加，
    并按 message id 去重。
    """

    # 对话历史（langchain BaseMessage 列表）
    messages: Annotated[list, add_messages]
    # 当前用户
    user_id: str
    user_type: str  # enterprise / individual
    session_id: str
    # 意图识别结果
    intent: str
    intent_confidence: float
    # 信息提取（仅 profile_update 路径填充）
    extracted_info: dict[str, Any]
    # 匹配结果
    matched_policies: list[dict[str, Any]]
    profile_updated: bool
    # 最终输出
    answer: str
    followup_questions: list[str]
    # 资格判定（policy_eligibility 路径填充）
    target_policy_id: Optional[str]      # 前端传入的目标政策ID
    eligibility_result: dict[str, Any]   # 资格判定结构化结果
