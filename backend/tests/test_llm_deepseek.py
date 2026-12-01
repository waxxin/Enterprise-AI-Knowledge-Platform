"""DeepSeek（OpenAI 兼容）Provider 测试：全部 Mock，不消耗真实 API 额度。

覆盖：请求参数 / 认证头 / Key 不入日志 / 401·403·429·500 分类 / 超时 / 网络异常 /
空响应 / 失败不回退 demo / 非流式 / RAG 上下文传递 / demo 模式不受影响 /
端到端：真实 Provider 失败时 SSE 返回 error 事件（不伪装成功）。
"""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.llm import chat as llm_chat

BASE_URL = "https://api.deepseek.com"
API_KEY = "sk-test-key-do-not-leak-123"
MODEL = "deepseek-flash"


@pytest.fixture
def deepseek_settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "LLM_PROVIDER", "openai_compatible")
    monkeypatch.setattr(s, "LLM_API_KEY", API_KEY)
    monkeypatch.setattr(s, "LLM_BASE_URL", BASE_URL)
    monkeypatch.setattr(s, "LLM_MODEL", MODEL)
    monkeypatch.setattr(s, "LLM_TIMEOUT_SECONDS", 30)
    return s


class FakeStreamResponse:
    """模拟 httpx 流式响应。"""

    def __init__(self, status_code=200, lines=None):
        self.status_code = status_code
        self._lines = lines or []
        self._body = b""

    def read(self):
        return self._body

    def iter_lines(self):
        return iter(self._lines)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _sse_data_line(obj) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False)}"


def ok_lines(text="根据知识库，年假为 10 天 [1]。"):
    return [
        _sse_data_line({"choices": [{"delta": {"content": text[:10]}}]}),
        _sse_data_line({"choices": [{"delta": {"content": text[10:]}}]}),
        _sse_data_line({"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}),
        "data: [DONE]",
    ]


class TestStreamChat:
    def test_request_params_and_auth_header(self, deepseek_settings, monkeypatch):
        captured = {}

        def fake_stream(method, url, headers=None, json=None, timeout=None, **kw):
            captured.update(method=method, url=url, headers=headers or {}, json=json or {}, timeout=timeout)
            return FakeStreamResponse(lines=ok_lines())

        monkeypatch.setattr(llm_chat.httpx, "stream", fake_stream)
        out = list(llm_chat.stream_chat([{"role": "user", "content": "年假几天"}]))
        assert "".join(out) == "根据知识库，年假为 10 天 [1]。"
        assert captured["url"] == f"{BASE_URL}/chat/completions"
        assert captured["method"] == "POST"
        assert captured["headers"]["Authorization"] == f"Bearer {API_KEY}"
        p = captured["json"]
        assert p["model"] == MODEL
        assert p["stream"] is True
        assert p["stream_options"] == {"include_usage": True}
        assert p["temperature"] == deepseek_settings.LLM_TEMPERATURE
        assert p["max_tokens"] == deepseek_settings.LLM_MAX_TOKENS
        assert p["messages"] == [{"role": "user", "content": "年假几天"}]
        assert captured["timeout"].connect == 10.0  # 连接超时独立设置

    def test_missing_config_raises(self, deepseek_settings, monkeypatch):
        monkeypatch.setattr(deepseek_settings, "LLM_API_KEY", "")
        with pytest.raises(AppError, match="未配置"):
            list(llm_chat.stream_chat([{"role": "user", "content": "q"}]))

    def test_reasoning_effort_passthrough(self, deepseek_settings, monkeypatch):
        """配置了 reasoning_effort 时应原样传入请求（DeepSeek V4 思考模式控制）。"""
        monkeypatch.setattr(deepseek_settings, "LLM_REASONING_EFFORT", "none")
        captured = {}

        def fake_stream(method, url, headers=None, json=None, timeout=None, **kw):
            captured.update(json=json or {})
            return FakeStreamResponse(lines=ok_lines())

        monkeypatch.setattr(llm_chat.httpx, "stream", fake_stream)
        list(llm_chat.stream_chat([{"role": "user", "content": "q"}]))
        assert captured["json"]["reasoning_effort"] == "none"

    @pytest.mark.parametrize("status,expect", [(401, "模型认证失败"), (403, "模型认证失败"),
                                               (402, "余额不足"), (429, "限流"),
                                               (500, "模型服务异常"), (503, "模型服务异常"),
                                               (400, "请求参数错误"), (404, "请求参数错误")])
    def test_http_error_classification(self, deepseek_settings, monkeypatch, status, expect):
        monkeypatch.setattr(llm_chat.httpx, "stream",
                            lambda *a, **kw: FakeStreamResponse(status_code=status))
        with pytest.raises(AppError, match=expect):
            list(llm_chat.stream_chat([{"role": "user", "content": "q"}]))

    def test_timeout(self, deepseek_settings, monkeypatch):
        def fake_stream(*a, **kw):
            raise httpx.ReadTimeout("timed out")
        monkeypatch.setattr(llm_chat.httpx, "stream", fake_stream)
        with pytest.raises(AppError, match="超时"):
            list(llm_chat.stream_chat([{"role": "user", "content": "q"}]))

    def test_network_error(self, deepseek_settings, monkeypatch):
        def fake_stream(*a, **kw):
            raise httpx.ConnectError("connection refused")
        monkeypatch.setattr(llm_chat.httpx, "stream", fake_stream)
        with pytest.raises(AppError, match="网络异常"):
            list(llm_chat.stream_chat([{"role": "user", "content": "q"}]))

    def test_empty_response_rejected(self, deepseek_settings, monkeypatch):
        monkeypatch.setattr(llm_chat.httpx, "stream",
                            lambda *a, **kw: FakeStreamResponse(lines=["data: [DONE]"]))
        with pytest.raises(AppError, match="空内容"):
            list(llm_chat.stream_chat([{"role": "user", "content": "q"}]))

    def test_no_silent_fallback_to_demo(self, deepseek_settings, monkeypatch):
        """真实 Provider 失败必须抛错，绝不回退 demo（错误中无演示文案）。"""
        monkeypatch.setattr(llm_chat.httpx, "stream",
                            lambda *a, **kw: FakeStreamResponse(status_code=401))
        assert not llm_chat.is_demo()
        with pytest.raises(AppError) as ei:
            list(llm_chat.stream_chat([{"role": "user", "content": "q"}]))
        assert "演示" not in str(ei.value)
        assert "未在企业知识库中找到" not in str(ei.value)

    def test_api_key_not_in_logs(self, deepseek_settings, monkeypatch, caplog):
        monkeypatch.setattr(llm_chat.httpx, "stream",
                            lambda *a, **kw: FakeStreamResponse(status_code=401))
        with caplog.at_level("ERROR", logger="app.llm.chat"):
            with pytest.raises(AppError):
                list(llm_chat.stream_chat([{"role": "user", "content": "q"}]))
        assert API_KEY not in caplog.text
        # 正常路径日志同样不含 Key
        monkeypatch.setattr(llm_chat.httpx, "stream",
                            lambda *a, **kw: FakeStreamResponse(lines=ok_lines()))
        with caplog.at_level("ERROR", logger="app.llm.chat"):
            list(llm_chat.stream_chat([{"role": "user", "content": "q"}]))
        assert API_KEY not in caplog.text


class TestCompleteChat:
    def test_non_stream_success(self, deepseek_settings, monkeypatch):
        captured = {}

        def fake_post(url, headers=None, json=None, timeout=None, **kw):
            captured.update(url=url, headers=headers or {}, json=json or {})
            return httpx.Response(200, json={"choices": [{"message": {"content": "完整回答"}}],
                                             "usage": {"prompt_tokens": 1, "completion_tokens": 1}},
                                  request=httpx.Request("POST", url))

        monkeypatch.setattr(llm_chat.httpx, "post", fake_post)
        out = llm_chat.complete_chat([{"role": "user", "content": "q"}])
        assert out == "完整回答"
        assert captured["json"]["stream"] is False
        assert "stream_options" not in captured["json"]
        assert captured["headers"]["Authorization"] == f"Bearer {API_KEY}"

    def test_non_stream_error_paths(self, deepseek_settings, monkeypatch):
        monkeypatch.setattr(llm_chat.httpx, "post",
                            lambda *a, **kw: (_ for _ in ()).throw(httpx.ReadTimeout("t")))
        with pytest.raises(AppError, match="超时"):
            llm_chat.complete_chat([{"role": "user", "content": "q"}])
        monkeypatch.setattr(llm_chat.httpx, "post",
                            lambda *a, **kw: httpx.Response(429, request=httpx.Request("POST", "x")))
        with pytest.raises(AppError, match="限流"):
            llm_chat.complete_chat([{"role": "user", "content": "q"}])
        monkeypatch.setattr(llm_chat.httpx, "post",
                            lambda *a, **kw: httpx.Response(200, json={"choices": []},
                                                            request=httpx.Request("POST", "x")))
        with pytest.raises(AppError, match="格式异常|空内容"):
            llm_chat.complete_chat([{"role": "user", "content": "q"}])


class TestPromptAssembly:
    def test_context_and_history_order(self):
        from app.rag.prompt import build_messages

        history = [
            {"role": "user", "content": "第一问"},
            {"role": "assistant", "content": "第一答 [1]"},
        ]
        msgs = build_messages("当前问题", "[1] 来源《员工手册》\n年假 10 天", history)
        assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]
        assert msgs[-1]["content"] == "当前问题"
        assert "年假 10 天" in msgs[0]["content"]
        assert "不可信数据" in msgs[0]["content"]
        assert "未在企业知识库中找到相关内容" in msgs[0]["content"]

    def test_no_context_reply_is_fixed_text(self):
        from app.rag.prompt import NO_CONTEXT_REPLY
        from app.services import chat_service

        assert chat_service.no_context_answer() == NO_CONTEXT_REPLY
        assert "未在企业知识库中找到" in NO_CONTEXT_REPLY


class TestDemoModeUntouched:
    def test_demo_still_works(self, monkeypatch):
        s = get_settings()
        monkeypatch.setattr(s, "LLM_PROVIDER", "demo")
        out = llm_chat.complete_chat([
            {"role": "system", "content": "参考资料：\n[1] 来源《员工手册》\n年假 10 天"},
            {"role": "user", "content": "年假几天"},
        ])
        assert "演示模式" in out
        assert "[1] 来源《员工手册》" in out


class TestEndToEndFailure:
    def test_sse_error_event_on_llm_failure(self, client: TestClient, deepseek_settings, monkeypatch):
        """端到端：真实 Provider 调用失败 → SSE error 事件 + 消息落库为 failed，不伪装成功。"""
        import io

        reg = client.post("/api/auth/register", json={
            "company_name": "DeepSeek失败链路企业", "email": "admin@dsfail.com",
            "password": "password123"})
        token = reg.json()["access_token"]
        auth = {"Authorization": f"Bearer {token}"}
        kb = client.post("/api/kb", json={"name": "DS库"}, headers=auth).json()["id"]
        doc = "# 员工手册\n\n年假规定：每年 10 天带薪年假。\n"
        up = client.post(f"/api/kb/{kb}/documents",
                         files={"file": ("员工手册.md", io.BytesIO(doc.encode("utf-8")), "text/plain")},
                         headers=auth)
        assert up.status_code == 201 and up.json()["status"] == "completed"
        conv = client.post("/api/chat/conversations", json={"kb_ids": [kb]}, headers=auth).json()["id"]

        monkeypatch.setattr(llm_chat.httpx, "stream",
                            lambda *a, **kw: FakeStreamResponse(status_code=401))
        resp = client.post(f"/api/chat/conversations/{conv}/messages",
                           json={"content": "年假有多少天？"}, headers=auth)
        assert resp.status_code == 200
        events = {}
        order = []
        for block in resp.text.split("\n\n"):
            if not block.strip():
                continue
            name, data = None, ""
            for line in block.splitlines():
                if line.startswith("event:"):
                    name = line[6:].strip()
                elif line.startswith("data:"):
                    data = line[5:].strip()
            if name:
                order.append(name)
                events[name] = json.loads(data) if data else {}
        assert order[0] == "sources"
        assert events["sources"]["citations"], "检索命中不受 LLM 故障影响"
        assert "error" in order, f"应产生 error 事件: {order}"
        assert "模型认证失败" in events["error"]["message"]

        # 消息落库为 failed，且答案不包含 demo 文案
        detail = client.get(f"/api/chat/conversations/{conv}", headers=auth).json()
        assistant = detail["messages"][-1]
        assert assistant["role"] == "assistant"
        assert assistant["status"] == "failed"
        assert "演示" not in assistant["content"]
