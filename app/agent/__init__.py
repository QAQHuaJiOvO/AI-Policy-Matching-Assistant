"""模块08 LangGraph 对话 Agent（设计文档第八章 8.1-8.9）

对外暴露：
- AgentState / AgentDeps
- build_agent_graph(deps): 构建编译后的 LangGraph 状态图
- ChatHistoryStore: 对话历史存储（Redis / 内存兜底）

设计要点：
- 节点以闭包形式绑定每请求依赖（db / llm / embedding / store / profile_service），
  避免全局可变状态，方便测试注入。
- MockLLMClient 时走规则兜底（意图/提取/QA），保证离线 demo 可运行，
  与项目整体 mock 兜底哲学一致（settings.AGENT_FALLBACK_TO_MOCK）。
"""

from __future__ import annotations

from app.agent.graph import AgentDeps, build_agent_graph
from app.agent.memory import ChatHistoryStore, get_chat_history_store
from app.agent.state import AgentState

__all__ = [
    "AgentState",
    "AgentDeps",
    "build_agent_graph",
    "ChatHistoryStore",
    "get_chat_history_store",
]
