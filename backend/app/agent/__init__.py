"""Agent 规划层：工具调用决策。

- openai_compatible: 真实 function calling
- demo: 确定性规划（仅调用知识库检索工具），回答显式标注演示模式
"""
from app.agent.planner import Plan, ToolCall, demo_planner, get_planner, openai_planner

__all__ = ["Plan", "ToolCall", "demo_planner", "get_planner", "openai_planner"]
