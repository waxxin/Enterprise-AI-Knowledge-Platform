"""模型适配层：Embedding 与 LLM 统一入口。

业务模块禁止直接调用模型 API，一律通过本模块。
- demo: 确定性哈希向量（仅供开发验证，禁止生产使用）
- openai_compatible: OpenAI 兼容 /embeddings 与 /chat/completions 接口

Embedding 健壮性约定：
- 分批在 embed_texts 内部完成，调用方无需感知批次；失败仅重试当前批次；
- 结果按 data[].index 重排（batch 内局部 index），与输入位置一一对应；
- 空文本不提交 API；本项目调用方（文档流水线/RAG 查询）无法安全接收
  “空位”结果（文本与向量错位比报错更危险），故存在空文本时明确报错；
- 向量维度必须等于 VECTOR_DIM，元素必须为有限数值（拒绝 None/NaN/±Inf）；
- 429/5xx/网络异常按指数退避重试（服务端 Retry-After 优先），401/403/402/400 不重试；
- 日志只含状态码/批次/重试次数/脱敏摘要，严禁出现 API Key 或 Authorization 头。
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import time

import httpx

from app.core.config import get_settings
from app.core.exceptions import AppError

logger = logging.getLogger("app.llm")

# 测试可替换为空实现，避免真实退避等待
_sleep = time.sleep

_SECRET_RE = re.compile(r"sk-[A-Za-z0-9_\-]{6,}")


def embed_texts(texts: list[str]) -> list[list[float]]:
    """批量生成文本向量。结果与输入等长且位置对应。"""
    if not texts:
        return []
    provider = get_settings().EMBEDDING_PROVIDER
    if provider == "openai_compatible":
        return _embed_openai_compatible(texts)
    if provider == "demo":
        return [_demo_vector(t) for t in texts]
    raise AppError(f"未配置 Embedding 供应商: {provider}（EMBEDDING_PROVIDER）")


def _embed_openai_compatible(texts: list[str]) -> list[list[float]]:
    settings = get_settings()
    if not settings.EMBEDDING_API_KEY or not settings.EMBEDDING_BASE_URL:
        raise AppError("Embedding 供应商未配置 API Key 或 Base URL")
    if not settings.EMBEDDING_MODEL.strip():
        raise AppError("Embedding 供应商未配置 EMBEDDING_MODEL")

    # 空文本不提交 API；调用方无法安全接收空位，明确报错（含位置）
    empty_positions = [i for i, t in enumerate(texts) if not isinstance(t, str) or not t.strip()]
    if empty_positions:
        shown = empty_positions[:10]
        raise AppError(f"Embedding 输入包含空文本（位置 {shown}），拒绝提交 API")

    dim = settings.VECTOR_DIM
    batch_size = max(1, int(settings.EMBEDDING_BATCH_SIZE))
    results: dict[int, list[float]] = {}
    for batch_no, start in enumerate(range(0, len(texts), batch_size)):
        batch_texts = texts[start : start + batch_size]
        vectors, usage = _embed_request(settings, batch_texts, batch_no)
        logger.info(
            "Embedding 批次=%s 文本数=%s usage=%s",
            batch_no,
            len(batch_texts),
            usage if usage else "不可用",
        )
        for offset, vec in enumerate(vectors):
            _validate_vector(vec, dim, start + offset)
            results[start + offset] = vec
    return [results[i] for i in range(len(texts))]


def _embed_request(
    settings, texts: list[str], batch_no: int
) -> tuple[list[list[float]], dict]:
    """单批次请求（含重试）。失败只影响当前批次，不重发已成功批次。"""
    url = f"{settings.EMBEDDING_BASE_URL.rstrip('/')}/embeddings"
    headers = {"Authorization": f"Bearer {settings.EMBEDDING_API_KEY}"}
    payload = {"model": settings.EMBEDDING_MODEL, "input": texts}
    max_retries = max(0, int(settings.EMBEDDING_MAX_RETRIES))
    attempt = 0
    while True:
        try:
            resp = httpx.post(
                url, headers=headers, json=payload, timeout=settings.EMBEDDING_TIMEOUT_SECONDS
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            if attempt >= max_retries:
                raise AppError(
                    f"Embedding 批次={batch_no} 网络异常/超时（已重试 {attempt} 次）: {type(exc).__name__}"
                ) from None
            attempt += 1
            delay = _retry_delay(attempt)
            logger.warning(
                "Embedding 批次=%s 网络异常(%s) 第 %s 次重试，退避 %ss",
                batch_no, type(exc).__name__, attempt, delay,
            )
            _sleep(delay)
            continue

        if resp.status_code == 200:
            return _parse_response(resp, len(texts), batch_no)

        detail = _safe_detail(resp.text)
        retryable = resp.status_code == 429 or resp.status_code >= 500
        if not retryable or attempt >= max_retries:
            logger.error(
                "Embedding 批次=%s 调用失败: HTTP %s %s（尝试 %s 次）",
                batch_no, resp.status_code, detail, attempt + 1,
            )
            raise _embed_error(resp.status_code, detail)
        attempt += 1
        retry_after = _retry_after_seconds(resp.headers)
        delay = retry_after if retry_after is not None else _retry_delay(attempt)
        logger.warning(
            "Embedding 批次=%s HTTP %s 第 %s 次重试，等待 %ss",
            batch_no, resp.status_code, attempt, delay,
        )
        _sleep(delay)
    # 不可达：循环内要么 return，要么 raise


def _parse_response(resp: httpx.Response, count: int, batch_no: int):
    """解析 200 响应：按 data[].index 重排并校验数量/唯一性/越界，返回 (向量, usage)。"""
    try:
        payload = resp.json()
    except ValueError:
        raise AppError(f"Embedding 批次={batch_no} 返回非 JSON 响应") from None
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != count:
        actual = len(data) if isinstance(data, list) else type(data).__name__
        raise AppError(
            f"Embedding 批次={batch_no} 返回数量 {actual} 与输入 {count} 不一致"
        )
    indexed: dict[int, list] = {}
    for item in data:
        if not isinstance(item, dict) or "embedding" not in item:
            raise AppError(f"Embedding 批次={batch_no} 返回条目缺少 embedding 字段")
        idx = item.get("index")
        if not isinstance(idx, int) or isinstance(idx, bool) or not (0 <= idx < count):
            raise AppError(f"Embedding 批次={batch_no} 返回 index 越界或非法: {idx!r}")
        if idx in indexed:
            raise AppError(f"Embedding 批次={batch_no} 返回 index 重复: {idx}")
        indexed[idx] = item["embedding"]
    # 数量一致 + index 唯一且在范围内 ⇒ 恰好覆盖全部位置，无缺失
    usage = payload.get("usage")
    return [indexed[i] for i in range(count)], usage if isinstance(usage, dict) else {}


def _validate_vector(vec, dim: int, position: int) -> None:
    """维度与数值有效性校验（None/非数值/NaN/±Inf 均拒绝），失败不写入向量库。"""
    if not isinstance(vec, (list, tuple)) or len(vec) != dim:
        actual = len(vec) if isinstance(vec, (list, tuple)) else type(vec).__name__
        raise AppError(
            f"Embedding 向量维度异常：位置 {position} 期望 {dim} 维（VECTOR_DIM），实际 {actual}"
        )
    for x in vec:
        if x is None or isinstance(x, bool) or not isinstance(x, (int, float)):
            raise AppError(f"Embedding 向量包含非数值元素：位置 {position}")
        if math.isnan(x) or math.isinf(x):
            raise AppError(f"Embedding 向量包含 NaN/Infinity：位置 {position}")


def _retry_delay(attempt: int) -> float:
    """指数退避：0.5s、1s、2s…（上限 8s）。"""
    return min(0.5 * (2 ** (attempt - 1)), 8.0)


def _retry_after_seconds(headers) -> float | None:
    """服务端 Retry-After 优先（整数秒，钳制到 [0, 60]），不可解析返回 None。"""
    try:
        value = float(headers.get("retry-after"))
    except (TypeError, ValueError):
        return None
    return min(max(value, 0.0), 60.0)


def _safe_detail(raw: bytes | str) -> str:
    """提取服务端错误摘要：仅保留 message，截断并抹除疑似密钥。"""
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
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


def _embed_error(status_code: int, detail: str = "") -> AppError:
    """按 HTTP 状态分类的 Embedding 错误（不重试路径），可安全透出。"""
    tail = f"：{detail}" if detail else ""
    if status_code in (401, 403):
        return AppError(f"Embedding 鉴权失败（HTTP {status_code}），请检查 EMBEDDING_API_KEY{tail}")
    if status_code == 402:
        return AppError(f"Embedding 账户余额/额度不足（HTTP 402）{tail}")
    if status_code == 429:
        return AppError(f"Embedding 调用限流（HTTP 429）{tail}")
    if status_code in (400, 404, 422):
        return AppError(
            f"Embedding 请求参数错误（HTTP {status_code}），请检查 EMBEDDING_MODEL 是否有效{tail}"
        )
    if status_code >= 500:
        return AppError(f"Embedding 服务端异常（HTTP {status_code}）{tail}")
    return AppError(f"Embedding 调用失败（HTTP {status_code}）{tail}")


def _demo_vector(text: str) -> list[float]:
    """确定性哈希向量：256 维，归一化。仅供开发/测试环境验证流程。"""
    dim = 256
    vec = [0.0] * dim
    tokens = text.split()
    if not tokens:
        tokens = [text]
    for token in tokens:
        digest = hashlib.md5(token.encode("utf-8")).digest()
        for i in range(0, len(digest), 2):
            idx = int.from_bytes(digest[i : i + 2], "big") % dim
            vec[idx] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]
