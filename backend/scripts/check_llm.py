"""DeepSeek（OpenAI 兼容）真实连通性检查脚本。

用法（在 backend 目录下）：
    .venv\\Scripts\\python.exe scripts/check_llm.py            # 正常链路：非流式 + 流式
    .venv\\Scripts\\python.exe scripts/check_llm.py --errors   # 追加错误路径（错误 Key / 错误模型 / 网络故障）

约束：
- 只读取 backend/.env 的配置，不依赖前端、不写数据库；
- 不打印 API Key（仅输出掩码）；
- 不做任何降级：调用失败即记录并返回非 0 退出码。
"""
from __future__ import annotations

import argparse
import os
import sys
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
# Settings 的 env_file 是相对路径 ".env"，固定工作目录到 backend 才能读对配置
os.chdir(BASE_DIR)

from app.core.config import get_settings  # noqa: E402
from app.core.exceptions import AppError  # noqa: E402
from app.llm import chat as llm_chat  # noqa: E402

MARK_OK = "[PASS]"
MARK_FAIL = "[FAIL]"
MARK_SKIP = "[SKIP]"

results: list[tuple[str, bool, str]] = []


def _mask(key: str) -> str:
    if not key:
        return "(未配置)"
    if len(key) <= 8:
        return "***"
    return f"{key[:3]}***{key[-2:]}"


def _record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))
    print(f"{MARK_OK if ok else MARK_FAIL} {name}: {detail}")


def print_config(settings) -> None:
    print("=" * 68)
    print("配置读取结果（不含密钥明文）")
    print("=" * 68)
    print(f"  LLM_PROVIDER      = {settings.LLM_PROVIDER}")
    print(f"  LLM_BASE_URL      = {settings.LLM_BASE_URL or '(空)'}")
    print(f"  LLM_MODEL         = {settings.LLM_MODEL or '(空)'}")
    print(f"  LLM_API_KEY       = {_mask(settings.LLM_API_KEY)}")
    print(f"  LLM_TEMPERATURE   = {settings.LLM_TEMPERATURE}")
    print(f"  LLM_MAX_TOKENS    = {settings.LLM_MAX_TOKENS}")
    print(f"  LLM_TIMEOUT_SEC   = {settings.LLM_TIMEOUT_SECONDS}")
    print(f"  EMBEDDING_PROVIDER= {settings.EMBEDDING_PROVIDER} (本次不改动)")
    print(f"  VECTOR_BACKEND    = {settings.VECTOR_BACKEND} (本次不改动)")
    print()


def check_config(settings) -> bool:
    problems = []
    if settings.LLM_PROVIDER != "openai_compatible":
        problems.append(f"LLM_PROVIDER={settings.LLM_PROVIDER}（应为 openai_compatible）")
    if not settings.LLM_API_KEY:
        problems.append("LLM_API_KEY 为空")
    if not settings.LLM_BASE_URL:
        problems.append("LLM_BASE_URL 为空")
    if not settings.LLM_MODEL:
        problems.append("LLM_MODEL 为空")
    if problems:
        _record("配置检查", False, "；".join(problems))
        return False
    _record("配置检查", True, "provider / base_url / model / key 均已配置")
    return True


PROMPT = [
    {"role": "system", "content": "你是企业知识库助手，回答必须简洁。"},
    {"role": "user", "content": "用一句话回答：1 加 1 等于几？"},
]


def check_non_stream(settings) -> bool:
    started = time.time()
    try:
        text = llm_chat.complete_chat(PROMPT)
    except AppError as exc:
        _record("非流式调用", False, f"{exc}（耗时 {int((time.time()-started)*1000)}ms）")
        return False
    except Exception as exc:  # noqa: BLE001
        _record("非流式调用", False, f"{type(exc).__name__}: {exc}")
        return False
    elapsed = int((time.time() - started) * 1000)
    usage = llm_chat.pop_usage() or {}
    ok = bool(text.strip())
    _record(
        "非流式调用",
        ok,
        f"模型={settings.LLM_MODEL} 状态=200 耗时={elapsed}ms 长度={len(text)} "
        f"usage={usage or '(未返回)'} 首段={text.strip()[:60]!r}",
    )
    return ok


def check_stream(settings) -> bool:
    started = time.time()
    first_token_ms = None
    parts: list[str] = []
    try:
        for delta in llm_chat.stream_chat(PROMPT):
            if first_token_ms is None:
                first_token_ms = int((time.time() - started) * 1000)
            parts.append(delta)
    except AppError as exc:
        _record("流式调用", False, f"{exc}")
        return False
    except Exception as exc:  # noqa: BLE001
        _record("流式调用", False, f"{type(exc).__name__}: {exc}")
        return False
    text = "".join(parts)
    total = int((time.time() - started) * 1000)
    usage = llm_chat.pop_usage() or {}
    ok = bool(text.strip())
    _record(
        "流式调用",
        ok,
        f"首token={first_token_ms}ms 总耗时={total}ms 增量数={len(parts)} 长度={len(text)} "
        f"usage={usage or '(未返回)'} 末段={text.strip()[:40]!r}",
    )
    return ok


def _with_settings(settings, **overrides):
    """临时覆盖配置项，返回恢复函数（供错误路径使用）。"""
    backup = {k: getattr(settings, k) for k in overrides}
    for k, v in overrides.items():
        setattr(settings, k, v)

    def restore() -> None:
        for k, v in backup.items():
            setattr(settings, k, v)

    return restore


def check_error_paths(settings) -> bool:
    print("\n--- 错误路径（真实 HTTP 请求，均不应回退 demo）---")
    all_ok = True

    # 1) 错误 Key → 401/403
    restore = _with_settings(settings, LLM_API_KEY="sk-invalid-key-for-connectivity-check")
    try:
        llm_chat.complete_chat(PROMPT)
        _record("错误 Key", False, "未抛出异常（不应发生）")
        all_ok = False
    except AppError as exc:
        ok = "认证失败" in str(exc)
        _record("错误 Key", ok, str(exc))
        all_ok = all_ok and ok
    finally:
        restore()

    # 2) 不存在的模型 → 400/404
    restore = _with_settings(settings, LLM_MODEL="not-exist-model-for-check")
    try:
        llm_chat.complete_chat(PROMPT)
        _record("错误模型名", False, "未抛出异常（不应发生）")
        all_ok = False
    except AppError as exc:
        msg = str(exc)
        ok = "模型" in msg and ("请求参数错误" in msg or "调用失败" in msg)
        _record("错误模型名", ok, msg)
        all_ok = all_ok and ok
    finally:
        restore()

    # 3) 不可达地址 → 网络异常（超时路径由单元测试 test_timeout 覆盖）
    restore = _with_settings(settings, LLM_BASE_URL="http://127.0.0.1:9")
    try:
        llm_chat.complete_chat(PROMPT)
        _record("网络不可达", False, "未抛出异常（不应发生）")
        all_ok = False
    except AppError as exc:
        ok = "网络异常" in str(exc)
        _record("网络不可达", ok, str(exc))
        all_ok = all_ok and ok
    finally:
        restore()

    return all_ok


def main() -> int:
    parser = argparse.ArgumentParser(description="DeepSeek 真实连通性检查")
    parser.add_argument("--errors", action="store_true", help="追加错误路径检查（会发起失败请求）")
    args = parser.parse_args()

    settings = get_settings()
    print_config(settings)

    if not check_config(settings):
        print("\n配置不完整，请先在 backend/.env 填入 LLM_API_KEY 后重试。")
        return 2

    ok = check_non_stream(settings)
    ok = check_stream(settings) and ok
    if args.errors:
        ok = check_error_paths(settings) and ok

    print("\n" + "=" * 68)
    failed = [r for r in results if not r[1]]
    print(f"结果：{len(results) - len(failed)}/{len(results)} 通过")
    for name, _, detail in failed:
        print(f"  {MARK_FAIL} {name}: {detail}")
    print("=" * 68)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
