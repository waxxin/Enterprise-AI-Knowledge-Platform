"""P1 整改测试：RAG 相关性门控与无关问题拒答。

验证结论限定：本测试运行于 demo 哈希 Embedding + 内存向量环境。
- coverage（词汇覆盖率）通道在 demo 下可验证；
- vector（语义余弦）通道在 demo 下无语义区分度（无关问题可达 0.21），
  其默认阈值 0.30 使该通道在 demo 下近似休眠；真实 Embedding 模式的
  效果需接入后按 scripts/rag_score_stats.py 重新校准阈值再验证。
"""
import io
import json

import pytest


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        name, data = None, ""
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data = line[5:].strip()
        if name:
            events.append((name, json.loads(data) if data else {}))
    return events


def _ask(client, token, conv_id, question):
    resp = client.post(
        f"/api/chat/conversations/{conv_id}/messages",
        json={"content": question},
        headers=_auth(token),
    )
    assert resp.status_code == 200, resp.text
    events = parse_sse(resp.text)
    citations = events[0][1]["citations"] if events and events[0][0] == "sources" else []
    answer = "".join(d["delta"] for name, d in events if name == "token")
    return answer, citations


DOC_HR = (
    "# 星辰科技员工手册\n\n"
    "## 年假规定\n"
    "入职满 1 年的员工每年享有 10 天带薪年假，需提前 3 个工作日申请。\n\n"
    "## 报销流程\n"
    "出差报销单必须在出差结束后 7 天内提交，超期不予受理。\n"
).encode("utf-8")

DOC_PRODUCT = (
    "星云平台产品说明\n"
    "星云平台是旗舰产品，当前版本号为 v3.2，标准版年费 12 万元。\n"
    "技术支持热线 400-800-1234。\n"
).encode("utf-8")


@pytest.fixture(scope="module")
def rag_ws(client):
    """企业 R：管理员 + 含两篇文档的知识库 + 一个空知识库。"""
    reg = client.post(
        "/api/auth/register",
        json={"company_name": "相关性测试企业R", "email": "admin@r.com", "password": "password123"},
    )
    assert reg.status_code == 200, reg.text
    token = reg.json()["access_token"]
    kb = client.post("/api/kb", json={"name": "R语料库"}, headers=_auth(token)).json()
    empty_kb = client.post("/api/kb", json={"name": "R空库"}, headers=_auth(token)).json()
    for name, content in (("员工手册.md", DOC_HR), ("星云平台.txt", DOC_PRODUCT)):
        up = client.post(
            f"/api/kb/{kb['id']}/documents",
            files={"file": (name, io.BytesIO(content), "text/plain")},
            headers=_auth(token),
        )
        assert up.status_code == 201 and up.json()["status"] == "completed", up.text
    conv = client.post(
        "/api/chat/conversations", json={"kb_ids": [kb["id"]]}, headers=_auth(token)
    ).json()
    empty_conv = client.post(
        "/api/chat/conversations", json={"kb_ids": [empty_kb["id"]]}, headers=_auth(token)
    ).json()
    return {"token": token, "kb_id": kb["id"], "conv": conv["id"], "empty_conv": empty_conv["id"]}


class TestRelevanceGating:
    def test_empty_kb_refuses(self, client, rag_ws):
        answer, citations = _ask(client, rag_ws["token"], rag_ws["empty_conv"], "年假有多少天？")
        assert citations == []
        assert "未在企业知识库中找到" in answer

    def test_relevant_question_answered(self, client, rag_ws):
        answer, citations = _ask(client, rag_ws["token"], rag_ws["conv"], "年假有多少天？")
        assert citations, "相关问题必须返回引用"
        assert "10 天带薪年假" in answer or any("10 天" in c["snippet"] for c in citations)

    def test_fully_irrelevant_refused(self, client, rag_ws):
        for q in ("量子计算纠错的最新学术进展是什么？", "今天本地天气如何？适合穿什么衣服？"):
            answer, citations = _ask(client, rag_ws["token"], rag_ws["conv"], q)
            assert citations == [], f"无关问题不应有引用: {q}"
            assert "未在企业知识库中找到" in answer, f"无关问题应拒答: {q}"

    def test_partial_overlap_irrelevant_refused(self, client, rag_ws):
        """只有部分关键词重合但实际无关的问题必须拒答。"""
        for q in ("年假期间可以去哪里旅游？", "报销发票抬头应该怎么写？"):
            answer, citations = _ask(client, rag_ws["token"], rag_ws["conv"], q)
            assert citations == [], f"部分重合无关问题不应有引用: {q} -> {[c['title'] for c in citations]}"
            assert "未在企业知识库中找到" in answer, f"部分重合无关问题应拒答: {q}"

    def test_paraphrase_not_refused(self, client, rag_ws):
        """表述变化但语义相关的问题不能轻易拒答（保留词汇锚点的改写）。"""
        for q in ("员工的带薪年假制度是怎样规定的？", "每年可以休几天假？", "出差后钱怎么退回来？"):
            answer, citations = _ask(client, rag_ws["token"], rag_ws["conv"], q)
            assert citations, f"语义相关问题被误拒: {q}"
            assert "未在企业知识库中找到" not in answer

    def test_irrelevant_hits_filtered_from_citations(self, client, rag_ws):
        """多个检索结果中只有部分相关时：相关内容保留、无关文档被过滤出引用。"""
        answer, citations = _ask(client, rag_ws["token"], rag_ws["conv"], "年假有多少天？")
        titles = [c["title"] for c in citations]
        assert "员工手册" in titles
        assert "星云平台" not in titles, f"无关文档不得出现在引用: {titles}"
        assert citations[0]["title"] == "员工手册"

    def test_multiturn_irrelevant_followup_refused(self, client, rag_ws):
        """多轮对话：上一轮命中相关文档，下一轮无关问题仍必须拒答。"""
        conv = client.post(
            "/api/chat/conversations", json={"kb_ids": [rag_ws["kb_id"]]}, headers=_auth(rag_ws["token"])
        ).json()
        a1, c1 = _ask(client, rag_ws["token"], conv["id"], "年假有多少天？")
        assert c1, "首轮应命中"
        a2, c2 = _ask(client, rag_ws["token"], conv["id"], "股票大盘今天涨了多少点？")
        assert c2 == [], "历史命中不得让后续无关问题错误命中"
        assert "未在企业知识库中找到" in a2

    def test_gating_configurable(self, client, rag_ws, monkeypatch):
        """门控可通过配置关闭/调整（不是硬编码行为）。"""
        from app.core.config import get_settings

        settings = get_settings()
        # 关闭门控：无关问题恢复旧行为（返回检索结果）——证明行为由配置驱动
        monkeypatch.setattr(settings, "RAG_RELEVANCE_ENABLED", False)
        try:
            answer, citations = _ask(client, rag_ws["token"], rag_ws["conv"], "量子计算纠错的最新学术进展是什么？")
            assert citations, "关闭门控后应恢复旧行为（不再拒答）"
        finally:
            monkeypatch.undo()
        # 恢复默认后重新拒答
        answer, citations = _ask(client, rag_ws["token"], rag_ws["conv"], "量子计算纠错的最新学术进展是什么？")
        assert citations == []


class TestRelevanceUnit:
    """门控纯函数边界条件（不依赖 HTTP）。"""

    def _chunk(self, content, coverage, vector):
        from app.rag import RetrievedChunk

        c = RetrievedChunk(chunk_id=1, document_id=1, kb_id=1, content=content, score=0.0)
        c.meta["coverage"] = coverage
        c.meta["vector"] = vector
        return c

    def test_coverage_channel(self, monkeypatch):
        from app.core.config import get_settings
        from app.rag.relevance import is_relevant

        s = get_settings()
        monkeypatch.setattr(s, "RAG_RELEVANCE_ENABLED", True)
        monkeypatch.setattr(s, "RAG_RELEVANCE_MIN_COVERAGE", 0.12)
        monkeypatch.setattr(s, "RAG_RELEVANCE_MIN_VECTOR", 0.30)
        assert is_relevant(self._chunk("x", 0.12, 0.0))  # 边界值取等通过
        assert not is_relevant(self._chunk("x", 0.11, 0.0))

    def test_vector_channel_alone(self, monkeypatch):
        """零词汇重叠但向量语义达标（真实 Embedding 场景）可通过。"""
        from app.core.config import get_settings
        from app.rag.relevance import is_relevant

        s = get_settings()
        monkeypatch.setattr(s, "RAG_RELEVANCE_ENABLED", True)
        monkeypatch.setattr(s, "RAG_RELEVANCE_MIN_VECTOR", 0.60)
        assert is_relevant(self._chunk("x", 0.0, 0.60))  # 边界值取等通过
        assert not is_relevant(self._chunk("x", 0.0, 0.59))

    def test_disabled_passes_all(self, monkeypatch):
        from app.core.config import get_settings
        from app.rag.relevance import filter_relevant

        s = get_settings()
        monkeypatch.setattr(s, "RAG_RELEVANCE_ENABLED", False)
        chunks = [self._chunk("x", 0.0, 0.0)]
        assert filter_relevant(chunks) == chunks

    def test_annotate_coverage(self, monkeypatch):
        from app.rag import RetrievedChunk
        from app.rag.relevance import annotate_coverage

        c = RetrievedChunk(chunk_id=1, document_id=1, kb_id=1, content="年假规定内容", score=0.0)
        annotate_coverage([c], ["年假", "不存在的词"])
        assert c.meta["coverage"] == 0.5
        annotate_coverage([c], [])
        assert c.meta["coverage"] == 0.0
