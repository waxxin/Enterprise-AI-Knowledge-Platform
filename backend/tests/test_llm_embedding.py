"""Embedding（OpenAI 兼容）健壮性测试：全部 Mock，禁止真实 API 调用。

覆盖：正常单条/多条 / index 顺序颠倒·重复·越界 / 数量不足 / 维度错误 /
NaN·Infinity·None / 空文本与全空输入 / 401·402·400 不重试 / 429·503·超时退避重试 /
超过最大重试 / Key 不入日志 / 多批次仅重试失败批次 / demo 路径不受影响。
"""
import json

import httpx
import pytest

import app.llm as llm
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.llm import embed_texts

BASE_URL = "https://api.siliconflow.cn/v1"
API_KEY = "sk-emb-test-key-do-not-leak-9876"
MODEL = "BAAI/bge-m3"
DIM = 1024


@pytest.fixture
def sleeps(monkeypatch) -> list[float]:
    """捕获退避等待时间，避免测试真实 sleep。"""
    captured: list[float] = []
    monkeypatch.setattr(llm, "_sleep", lambda sec: captured.append(sec))
    return captured


@pytest.fixture
def sf_settings(monkeypatch, sleeps):
    s = get_settings()
    monkeypatch.setattr(s, "EMBEDDING_PROVIDER", "openai_compatible")
    monkeypatch.setattr(s, "EMBEDDING_API_KEY", API_KEY)
    monkeypatch.setattr(s, "EMBEDDING_BASE_URL", BASE_URL)
    monkeypatch.setattr(s, "EMBEDDING_MODEL", MODEL)
    monkeypatch.setattr(s, "VECTOR_DIM", DIM)
    monkeypatch.setattr(s, "EMBEDDING_BATCH_SIZE", 16)
    monkeypatch.setattr(s, "EMBEDDING_TIMEOUT_SECONDS", 30)
    monkeypatch.setattr(s, "EMBEDDING_MAX_RETRIES", 3)
    return s


def make_vec(seed: int, dim: int = DIM) -> list[float]:
    """确定性有限数值向量（元素绝对值 < 1，无 NaN/Inf）。"""
    return [((seed * 37 + i) % 97 - 48) / 64.0 for i in range(dim)]


def resp(status_code: int, body=None, headers=None, url="https://x") -> httpx.Response:
    kwargs = {"request": httpx.Request("POST", url)}
    if headers:
        kwargs["headers"] = headers
    if body is not None:
        kwargs["json"] = body
    return httpx.Response(status_code, **kwargs)


def resp_json(status_code: int, body: dict, url="https://x") -> httpx.Response:
    """以原始文本构造响应（json.dumps 默认允许 NaN/Inf 字面量，模拟服务端返回坏数据）。"""
    return httpx.Response(
        status_code,
        content=json.dumps(body).encode("utf-8"),
        headers={"content-type": "application/json"},
        request=httpx.Request("POST", url),
    )


def ok_body(vectors, indices=None, usage=None) -> dict:
    idx = list(indices) if indices is not None else list(range(len(vectors)))
    body = {"data": [{"index": i, "embedding": v} for i, v in zip(idx, vectors)]}
    if usage is not None:
        body["usage"] = usage
    return body


class TestNormal:
    def test_single_text(self, sf_settings, monkeypatch, caplog):
        captured = {}
        vec = make_vec(1)

        def fake_post(url, headers=None, json=None, timeout=None, **kw):
            captured.update(url=url, headers=headers or {}, json=json or {}, timeout=timeout)
            return resp(200, ok_body([vec], usage={"prompt_tokens": 7, "total_tokens": 7}))

        monkeypatch.setattr(llm.httpx, "post", fake_post)
        with caplog.at_level("INFO", logger="app.llm"):
            out = embed_texts(["员工手册中年假规定"])
        assert out == [vec]
        assert captured["url"] == f"{BASE_URL}/embeddings"
        assert captured["headers"]["Authorization"] == f"Bearer {API_KEY}"
        assert captured["json"] == {"model": MODEL, "input": ["员工手册中年假规定"]}
        assert captured["timeout"] == 30
        assert "'prompt_tokens': 7" in caplog.text  # usage 原样记录，不虚构

    def test_multiple_texts_order_preserved(self, sf_settings, monkeypatch):
        texts = ["第一条", "第二条", "第三条"]
        vecs = [make_vec(i) for i in range(3)]
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **kw: resp(200, ok_body(vecs)))
        assert embed_texts(texts) == vecs

    def test_usage_absent_logged_as_unavailable(self, sf_settings, monkeypatch, caplog):
        monkeypatch.setattr(llm.httpx, "post",
                            lambda *a, **kw: resp(200, ok_body([make_vec(2)])))
        with caplog.at_level("INFO", logger="app.llm"):
            embed_texts(["t"])
        assert "不可用" in caplog.text


class TestIndexHandling:
    def test_index_shuffled(self, sf_settings, monkeypatch):
        """返回乱序（index 2,0,1）时按 index 重排回原始位置。"""
        texts = ["t0", "t1", "t2"]
        vecs = [make_vec(10), make_vec(11), make_vec(12)]
        monkeypatch.setattr(llm.httpx, "post",
                            lambda *a, **kw: resp(200, ok_body(
                                [vecs[2], vecs[0], vecs[1]], indices=[2, 0, 1])))
        assert embed_texts(texts) == vecs

    def test_index_duplicated(self, sf_settings, monkeypatch):
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **kw: resp(
            200, {"data": [{"index": 0, "embedding": make_vec(1)},
                           {"index": 0, "embedding": make_vec(2)}]}))
        with pytest.raises(AppError, match="index 重复"):
            embed_texts(["a", "b"])

    def test_index_out_of_range(self, sf_settings, monkeypatch):
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **kw: resp(
            200, {"data": [{"index": 0, "embedding": make_vec(1)},
                           {"index": 5, "embedding": make_vec(2)}]}))
        with pytest.raises(AppError, match="index 越界"):
            embed_texts(["a", "b"])

    def test_missing_items(self, sf_settings, monkeypatch):
        monkeypatch.setattr(llm.httpx, "post",
                            lambda *a, **kw: resp(200, ok_body([make_vec(1)])))
        with pytest.raises(AppError, match="返回数量 1 与输入 2 不一致"):
            embed_texts(["a", "b"])


class TestVectorValidation:
    def test_wrong_dim(self, sf_settings, monkeypatch):
        monkeypatch.setattr(llm.httpx, "post",
                            lambda *a, **kw: resp(200, ok_body([make_vec(1, dim=10)])))
        with pytest.raises(AppError, match="维度异常.*期望 1024 维.*实际 10"):
            embed_texts(["a"])

    def test_nan_rejected(self, sf_settings, monkeypatch):
        bad = make_vec(1)
        bad[3] = float("nan")
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **kw: resp_json(200, ok_body([bad])))
        with pytest.raises(AppError, match="NaN/Infinity.*位置 0"):
            embed_texts(["a"])

    def test_infinity_rejected(self, sf_settings, monkeypatch):
        bad = make_vec(1)
        bad[7] = float("inf")
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **kw: resp_json(200, ok_body([bad])))
        with pytest.raises(AppError, match="NaN/Infinity"):
            embed_texts(["a"])

    def test_none_element_rejected(self, sf_settings, monkeypatch):
        bad = make_vec(1)
        bad[0] = None
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **kw: resp(200, ok_body([bad])))
        with pytest.raises(AppError, match="非数值"):
            embed_texts(["a"])


class TestEmptyText:
    def test_empty_text_rejected_with_position(self, sf_settings, monkeypatch):
        """调用方无法安全接收空位：混入空文本必须明确报错，且不发起 API 请求。"""
        calls = []
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **kw: calls.append(1))
        with pytest.raises(AppError, match=r"空文本.*位置 \[0\]"):
            embed_texts(["", "有效文本"])
        assert calls == []

    def test_whitespace_only_rejected(self, sf_settings, monkeypatch):
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **kw: None)
        with pytest.raises(AppError, match="空文本"):
            embed_texts(["有效", "   "])

    def test_all_empty_rejected(self, sf_settings, monkeypatch):
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **kw: None)
        with pytest.raises(AppError, match="空文本"):
            embed_texts(["", ""])


class TestHttpErrors:
    @pytest.mark.parametrize("status,expect", [(401, "鉴权失败"), (403, "鉴权失败"),
                                               (402, "余额/额度不足"), (400, "请求参数错误")])
    def test_non_retryable_single_attempt(self, sf_settings, monkeypatch, status, expect):
        calls = []

        def fake_post(*a, **kw):
            calls.append(1)
            return resp(status, {"error": {"message": "bad request"}})

        monkeypatch.setattr(llm.httpx, "post", fake_post)
        with pytest.raises(AppError, match=expect):
            embed_texts(["a"])
        assert len(calls) == 1  # 不重试

    def test_429_retry_then_success_with_retry_after(self, sf_settings, monkeypatch, sleeps):
        seq = [resp(429, headers={"Retry-After": "3"}),
               resp(200, ok_body([make_vec(1)]))]
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **kw: seq.pop(0))
        assert embed_texts(["a"]) == [make_vec(1)]
        assert sleeps == [3.0]  # 服务端 Retry-After 优先于指数退避

    def test_503_retry_then_success(self, sf_settings, monkeypatch, sleeps):
        seq = [resp(503), resp(503), resp(200, ok_body([make_vec(1)]))]
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **kw: seq.pop(0))
        assert embed_texts(["a"]) == [make_vec(1)]
        assert sleeps == [0.5, 1.0]

    def test_timeout_retry_then_success(self, sf_settings, monkeypatch, sleeps):
        outcomes = [httpx.ReadTimeout("t"), httpx.ReadTimeout("t"),
                    resp(200, ok_body([make_vec(1)]))]

        def fake_post(*a, **kw):
            item = outcomes.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        monkeypatch.setattr(llm.httpx, "post", fake_post)
        assert embed_texts(["a"]) == [make_vec(1)]
        assert sleeps == [0.5, 1.0]

    def test_exhausted_retries_fails_clearly(self, sf_settings, monkeypatch, sleeps):
        calls = []
        monkeypatch.setattr(llm.httpx, "post",
                            lambda *a, **kw: calls.append(1) or resp(429))
        with pytest.raises(AppError, match="限流"):
            embed_texts(["a"])
        assert len(calls) == 4  # 首次 + 3 次重试，无无限循环
        assert sleeps == [0.5, 1.0, 2.0]

    def test_network_error_retry_then_exhausted(self, sf_settings, monkeypatch):
        monkeypatch.setattr(llm.httpx, "post",
                            lambda *a, **kw: (_ for _ in ()).throw(httpx.ConnectError("refused")))
        with pytest.raises(AppError, match="网络异常/超时.*已重试 3 次"):
            embed_texts(["a"])


class TestLoggingSafety:
    def test_api_key_not_in_logs(self, sf_settings, monkeypatch, caplog):
        body = {"error": {"message": f"invalid key {API_KEY} in request"}}
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **kw: resp(401, body))
        with caplog.at_level("ERROR", logger="app.llm"):
            with pytest.raises(AppError):
                embed_texts(["a"])
        assert API_KEY not in caplog.text
        assert "sk-***" in caplog.text
        assert "Authorization" not in caplog.text


class TestBatching:
    def test_failed_batch_retried_alone(self, sf_settings, monkeypatch, sleeps):
        """batch_size=2、4 条文本：第 2 批失败重试，第 1 批成功不重发。"""
        monkeypatch.setattr(sf_settings, "EMBEDDING_BATCH_SIZE", 2)
        posts: list[list[str]] = []
        batch2_attempts = {"n": 0}

        def fake_post(url, headers=None, json=None, timeout=None, **kw):
            texts_in = json["input"]
            posts.append(texts_in)
            if texts_in == ["t2", "t3"]:
                batch2_attempts["n"] += 1
                if batch2_attempts["n"] == 1:
                    return resp(500)  # 仅第二批首次失败
            return resp(200, ok_body([make_vec(50 + i) for i in range(len(texts_in))]))

        monkeypatch.setattr(llm.httpx, "post", fake_post)
        out = embed_texts(["t0", "t1", "t2", "t3"])
        assert len(out) == 4
        assert out[0] == make_vec(50) and out[1] == make_vec(51)
        assert out[2] == make_vec(50) and out[3] == make_vec(51)
        assert posts.count(["t0", "t1"]) == 1  # 成功批次不重发
        assert posts.count(["t2", "t3"]) == 2  # 失败批次仅自身重试
        assert len(sleeps) == 1


class TestDemoUntouched:
    def test_demo_provider_still_works(self, monkeypatch):
        s = get_settings()
        monkeypatch.setattr(s, "EMBEDDING_PROVIDER", "demo")
        out = embed_texts(["迟到 如何 处理"])
        assert len(out) == 1 and len(out[0]) == 256

    def test_empty_input_list(self):
        assert embed_texts([]) == []
