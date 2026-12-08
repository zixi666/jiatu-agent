"""Agent 对话状态：消息历史 + 当前教练 + 待确认写操作。"""

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    # add_messages 负责追加并按 id 去重，节点只返回新增消息
    messages: Annotated[list[AnyMessage], add_messages]
    # 当前教练，所有工具都用它做数据隔离
    coach_id: int
    # 写操作预览：工具只写这里，用户确认后才真正落库
    pending_action: dict[str, Any] | None
    # 点 C 后暂存的原动作，下一轮按原参数做增量修改
    editing_action: dict[str, Any] | None
    # 调度器选中的领域：student / lesson / schedule / general
    domain: str | None
    # 本轮是否已由确认节点处理完，处理完直接结束
    handled: bool
    # 本轮确认执行后产生的结构化结果（目前是排课落库后发送的短信），供接口回显
    notifications: list[dict[str, Any]] | None
