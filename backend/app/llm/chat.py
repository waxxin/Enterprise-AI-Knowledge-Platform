"""对话模型适配：统一流式与非流式接口。

- openai_compatible: OpenAI 兼容 /chat/completions（DeepSeek 官方 API 即此协议，
  配置 LLM_BASE_URL=https://api.deepseek.com 即接入）
- demo: 抽取式回答（基于检索片段拼接），仅用于开发验证，响应中会标记演示模式

故障约定：真实模型调用失败（认证/限流/服务异常/网络/空响应）一律抛出 AppError，
由 SSE error 事件透出给前端；禁止静默回退到 demo 供应商。
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator

import httpx

from app.core.config import get_settings
from app.core.exceptions import AppError

logger = logging.getLogger("app.llm.chat")

DEMO_NOTICE = "\n\n> 演示模式：当前未配置大模型，以上内容由检索片段直接拼接生成。"


def is_demo() -> bool:
    return get_settings().LLM_PROVIDER == "demo"


def stream_chat(messages: list[dict]) -> Iterator[str]:
    """流式生成回答，逐段产出文本增量。"""
    provider = get_settings().LLM_PROVIDER
    if provider == "openai_compatible":
        yield from _stream_openai_compatible(messages)
        return
    if provider == "demo":
        yield from _stream_demo(messages)
        return
    raise AppError(f"未配置对话模型供应商: {provider}（LLM_PROVIDER）")


def complete_chat(messages: list[dict]) -> str:
    """非流式生成：一次性返回完整回答文本（OpenAI 兼容 stream=False）。"""
    provider = get_settings().LLM_PROVIDER
    if provider == "openai_compatible":
        return _complete_openai_compatible(messages)
    if provider == "demo":
        return "".join(_stream_demo(messages))
    raise AppError(f"未配置对话模型供应商: {provider}（LLM_PROVIDER）")


def _stream_demo(messages: list[dict]) -> Iterator[str]:
    """抽取式演示回答：取最后一条用户问题与上下文，拼装带引用的答案。

    明确标注为演示模式，避免被误认为真实模型输出。
    """
    system = next((m["content"] for m in messages if m["role"] == "system"), "")
    question = next(
        (m["content"] for m in reversed(messages) if m["role"] == "user"), ""
    )
    context = system.split("参考资料：", 1)[-1] if "参考资料：" in system else ""
    # 上下文按引用块拆分：[1] 来源《...》\n正文
    blocks = [b.strip() for b in re.split(r"\n\n(?=\[\d+\])", context) if b.strip()]
    picked = [b for b in blocks if b.startswith("[")][:3]

    if not picked:
        answer = "未在企业知识库中找到与该问题相关的内容。\n\n建议：确认文档已上传并完成解析，或更换问题描述。"
    else:
        answer = f"根据企业知识库检索到的内容，针对“{question}”的回答如下：\n\n"
        answer += "\n\n".join(picked)
        answer += "\n\n以上内容摘自右侧列出的来源文档。"
    answer += DEMO_NOTICE

    # 分段产出，模拟流式体验（不做人为延迟，避免拖慢真实使用）
    step = 24
    for i in range(0, len(answer), step):
        yield answer[i : i + step]


_SECRET_RE = re.compile(r"sk-[A-Za-z0-9_\-]{6,}")


def _safe_detail(raw: bytes | str) -> str:
    """提取服务端错误摘要：仅保留 message，截断并抹除疑似密钥，可安全返回前端。"""
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", errors="replace")
    else:
        text = raw
    try:
        payload = json.loads(text)
        error = payload.get("error")
        if isinstance(error, dict):
            text = str(error.get("message") or error.get("type") or text)
        elif error:
            text = str(error)
    except (json.JSONDecodeError, ValueError):
        pass
    text = _SECRET_RE.sub("sk-***", " ".join(text.split()))
    return text[:200]


def _llm_error(status_code: int, detail: str = "") -> AppError:
    """按 HTTP 状态分类的模型调用错误（向前端透出可识别信息，不静默降级）。"""
    tail = f"：{detail}" if detail else ""
    if status_code in (401, 403):
        return AppError(f"模型认证失败（HTTP {status_code}），请检查 LLM_API_KEY 配置")
    if status_code == 402:
        # DeepSeek 余额不足返回 402（{"error":{"message":"Insufficient Balance"}}）
        return AppError(f"模型账户余额不足（HTTP 402），请充值后重试{tail}")
    if status_code == 429:
        return AppError("模型调用限流（HTTP 429），请稍后重试")
    if status_code in (400, 404, 422):
        return AppError(
            f"模型或请求参数错误（HTTP {status_code}），请检查 LLM_MODEL 是否为该服务支持的模型{tail}"
        )
    if status_code >= 500:
        return AppError(f"模型服务异常（HTTP {status_code}），请稍后重试")
    return AppError(f"模型调用失败（HTTP {status_code}）{tail}")


def _http_timeout(settings) -> httpx.Timeout:
    """连接超时固定 10 秒，读/写/池超时取 LLM_TIMEOUT_SECONDS。"""
    return httpx.Timeout(
        settings.LLM_TIMEOUT_SECONDS, connect=10.0, write=settings.LLM_TIMEOUT_SECONDS
    )


def _stream_openai_compatible(messages: list[dict]) -> Iterator[str]:
    settings = get_settings()
    if not settings.LLM_API_KEY or not settings.LLM_BASE_URL or not settings.LLM_MODEL:
        raise AppError("对话模型未配置（LLM_API_KEY / LLM_BASE_URL / LLM_MODEL）")

    url = f"{settings.LLM_BASE_URL.rstrip('/')}/chat/completions"
    payload = _chat_payload(settings, messages, stream=True)
    produced = False
    try:
        with httpx.stream(
            "POST",
            url,
            headers={"Authorization": f"Bearer {settings.LLM_API_KEY}"},
            json=payload,
            timeout=_http_timeout(settings),
        ) as resp:
            if resp.status_code != 200:
                # 日志只含状态码与脱敏摘要，不含请求头（API Key 不入日志）
                detail = _safe_detail(resp.read())
                logger.error("LLM 调用失败: %s %s", resp.status_code, detail)
                raise _llm_error(resp.status_code, detail)
            for line in resp.iter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = chunk.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    text = delta.get("content")
                    if text:
                        produced = True
                        yield text
                usage = chunk.get("usage")
                if usage:
                    _record_usage(usage)
    except httpx.TimeoutException as exc:
        logger.error("LLM 请求超时: %s", type(exc).__name__)
        raise AppError("模型请求超时，请稍后重试") from exc
    except httpx.HTTPError as exc:
        logger.error("LLM 网络异常: %s", type(exc).__name__)
        raise AppError("模型网络异常，请检查网络与 LLM_BASE_URL 配置") from exc

    if not produced:
        # 空响应视为失败而非静默输出空答案
        logger.error("LLM 返回空内容（model=%s）", settings.LLM_MODEL)
        raise AppError("模型返回空内容，请稍后重试")


def _chat_payload(settings, messages: list[dict], *, stream: bool) -> dict:
    payload = {
        "model": settings.LLM_MODEL,
        "messages": messages,
        "temperature": settings.LLM_TEMPERATURE,
        "max_tokens": settings.LLM_MAX_TOKENS,
        "stream": stream,
    }
    if settings.LLM_REASONING_EFFORT:
        # DeepSeek V4：reasoning_effort=none 关闭思考模式（文档参数，省 token 与延迟）
        payload["reasoning_effort"] = settings.LLM_REASONING_EFFORT
    if stream:
        payload["stream_options"] = {"include_usage": True}
    return payload


def _complete_openai_compatible(messages: list[dict]) -> str:
    settings = get_settings()
    if not settings.LLM_API_KEY or not settings.LLM_BASE_URL or not settings.LLM_MODEL:
        raise AppError("对话模型未配置（LLM_API_KEY / LLM_BASE_URL / LLM_MODEL）")

    url = f"{settings.LLM_BASE_URL.rstrip('/')}/chat/completions"
    try:
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {settings.LLM_API_KEY}"},
            json=_chat_payload(settings, messages, stream=False),
            timeout=_http_timeout(settings),
        )
    except httpx.TimeoutException as exc:
        logger.error("LLM 请求超时: %s", type(exc).__name__)
        raise AppError("模型请求超时，请稍后重试") from exc
    except httpx.HTTPError as exc:
        logger.error("LLM 网络异常: %s", type(exc).__name__)
        raise AppError("模型网络异常，请检查网络与 LLM_BASE_URL 配置") from exc
    if resp.status_code != 200:
        detail = _safe_detail(resp.text)
        logger.error("LLM 调用失败: %s %s", resp.status_code, detail)
        raise _llm_error(resp.status_code, detail)
    try:
        content = resp.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, ValueError) as exc:
        logger.error("LLM 响应格式异常: %s", exc)
        raise AppError("模型响应格式异常，请稍后重试") from exc
    if not content:
        logger.error("LLM 返回空内容（model=%s）", settings.LLM_MODEL)
        raise AppError("模型返回空内容，请稍后重试")
    usage = resp.json().get("usage")
    if usage:
        _record_usage(usage)
    return content


_usage: dict | None = None


def _record_usage(usage: dict) -> None:
    global _usage
    _usage = usage


def pop_usage() -> dict | None:
    """取出最近一次流式调用的 usage（结束事件带出）。"""
    global _usage
    usage, _usage = _usage, None
    return usage
