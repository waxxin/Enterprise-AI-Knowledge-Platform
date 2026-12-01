"""Agent 规划器：决定下一步调用哪个工具或给出最终回答。

- openai_compatible：OpenAI 兼容 function calling（非流式，便于解析 tool_calls）
- demo：确定性规划——必须先调用 kb_search，随后基于检索结果拼装回答，
  并在回答中明确标注演示模式，不伪装成模型推理
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

import httpx

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.llm.chat import DEMO_NOTICE

logger = logging.getLogger("app.agent.planner")


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class Plan:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


def get_planner():
    provider = get_settings().LLM_PROVIDER
    if provider == "openai_compatible":
        return openai_planner
    return demo_planner


# --------------------------------------------------------------------------
# 演示规划器
# --------------------------------------------------------------------------

def demo_planner(messages: list[dict], tools: list[dict]) -> Plan:
    tool_messages = [m for m in messages if m.get("role") == "tool"]
    if not tool_messages:
        question = next(
            (m["content"] for m in reversed(messages) if m["role"] == "user"), ""
        )
        return Plan(
            tool_calls=[ToolCall(id="call_kb_1", name="kb_search", arguments={"query": question})]
        )

    hits: list[dict] = []
    for message in tool_messages:
        try:
            payload = json.loads(message.get("content") or "{}")
        except json.JSONDecodeError:
            continue
        if payload.get("tool") == "kb_search":
            hits = payload.get("hits") or []

    question = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
    if not hits:
        answer = (
            f"针对“{question}”，知识库检索未返回相关内容。\n\n"
            "建议：确认相关文档已上传并完成解析，或在问题中补充关键词。"
        )
    else:
        lines = [f"根据企业知识库检索结果，针对“{question}”的回答如下：\n"]
        for hit in hits[:3]:
            lines.append(f"[{hit['index']}] {hit['content']}")
        lines.append("\n以上内容摘自工具返回的知识库片段。")
        answer = "\n\n".join(lines)

    answer += (
        "\n\n> 演示模式：当前未配置大模型，Agent 采用确定性规划（仅调用知识库检索工具），"
        "数据库/API 工具需接入真实模型后由其自主决策调用。" + DEMO_NOTICE
    )
    return Plan(content=answer)


# --------------------------------------------------------------------------
# OpenAI 兼容规划器
# --------------------------------------------------------------------------

def openai_planner(messages: list[dict], tools: list[dict]) -> Plan:
    settings = get_settings()
    if not settings.LLM_API_KEY or not settings.LLM_BASE_URL or not settings.LLM_MODEL:
        raise AppError("Agent 需要配置对话模型（LLM_API_KEY / LLM_BASE_URL / LLM_MODEL）")

    payload = {
        "model": settings.LLM_MODEL,
        "messages": messages,
        "tools": [{"type": "function", "function": tool} for tool in tools],
        "tool_choice": "auto",
        "temperature": settings.LLM_TEMPERATURE,
        "max_tokens": settings.LLM_MAX_TOKENS,
        "stream": False,
    }
    url = f"{settings.LLM_BASE_URL.rstrip('/')}/chat/completions"
    try:
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {settings.LLM_API_KEY}"},
            json=payload,
            timeout=settings.LLM_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as exc:
        raise AppError(f"模型网络异常: {exc}") from exc

    if resp.status_code != 200:
        logger.error("Agent 规划失败: %s %s", resp.status_code, resp.text[:300])
        raise AppError(f"模型调用失败（HTTP {resp.status_code}）")

    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise AppError("模型未返回有效结果")
    message = choices[0].get("message") or {}

    calls: list[ToolCall] = []
    for idx, call in enumerate(message.get("tool_calls") or []):
        fn = call.get("function") or {}
        try:
            arguments = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            arguments = {}
        calls.append(
            ToolCall(
                id=call.get("id") or f"call_{idx}",
                name=fn.get("name") or "",
                arguments=arguments if isinstance(arguments, dict) else {},
            )
        )

    return Plan(content=message.get("content") or "", tool_calls=calls)
