"""LLM 封装：走 OpenAI 兼容接口，负责消息与工具调用的格式转换。

不引入 langchain-openai，避免额外依赖和版本约束；
LangGraph 节点只依赖 chat() 一个函数。
"""

import json
from collections.abc import Iterable
from typing import Any

from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from openai import OpenAI

from app.config import get_settings

_client: OpenAI | None = None


def get_client() -> OpenAI:
    """进程内复用客户端，让底层连接池生效。"""
    global _client
    if _client is None:
        settings = get_settings()
        _client = OpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            timeout=60,
        )
    return _client


def _to_openai(messages: Iterable[AnyMessage]) -> list[dict]:
    """LangChain 消息 → OpenAI 消息；工具调用与工具结果按协议映射。"""
    result: list[dict] = []
    for message in messages:
        if isinstance(message, SystemMessage):
            result.append({"role": "system", "content": message.content})
        elif isinstance(message, HumanMessage):
            result.append({"role": "user", "content": message.content})
        elif isinstance(message, AIMessage):
            item: dict[str, Any] = {
                "role": "assistant",
                "content": message.content or None,
            }
            if message.tool_calls:
                # 我们内部用 dict 存参数，OpenAI 要求 arguments 是 JSON 字符串
                item["tool_calls"] = [
                    {
                        "id": call["id"],
                        "type": "function",
                        "function": {
                            "name": call["name"],
                            "arguments": json.dumps(call["args"], ensure_ascii=False),
                        },
                    }
                    for call in message.tool_calls
                ]
            result.append(item)
        elif isinstance(message, ToolMessage):
            result.append(
                {
                    "role": "tool",
                    "tool_call_id": message.tool_call_id,
                    "content": message.content,
                }
            )
    return result


def chat(messages: list[AnyMessage], tools: list[dict] | None = None) -> AIMessage:
    """调用一次模型，返回 AIMessage（可能带 tool_calls）。"""
    settings = get_settings()
    payload: dict[str, Any] = {
        "model": settings.llm_model,
        "messages": _to_openai(messages),
        "temperature": 0,  # 排课/查数据要稳定，不要发挥
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    response = get_client().chat.completions.create(**payload)
    message = response.choices[0].message
    # 统一成 LangChain 的 tool_calls 结构（name / args / id）
    tool_calls = [
        {
            "id": call.id,
            "name": call.function.name,
            "args": json.loads(call.function.arguments or "{}"),
        }
        for call in (message.tool_calls or [])
    ]
    return AIMessage(content=message.content or "", tool_calls=tool_calls)
