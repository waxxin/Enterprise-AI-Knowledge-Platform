"""真实 Qdrant 集成测试（P0-1 修复验证）。

运行方式：启动 Qdrant（默认 http://localhost:6333）后：
    cd backend
    $env:VECTOR_BACKEND="qdrant"; $env:VECTOR_COLLECTION="it_kb_chunks"; $env:DATABASE_URL="sqlite:///./it_qdrant.db"
    .venv\\Scripts\\python -m pytest tests/test_qdrant_integration.py -v

Qdrant 不可达时整个模块显式跳过（skip，不计为通过）。

覆盖验收项：
- 双租户各自建库上传文档，向量检索正常返回结果
- 租户 A 无法检索到租户 B 的文档（tenant_id 过滤强制）
- 指定知识库范围之外的文档不被检索（kb_id MatchAny 过滤）
- 不发生 MatchValue 参数类型错误
- Collection 维度与配置不一致时快速失败
"""
from __future__ import annotations

import os

import pytest
from qdrant_client import QdrantClient

QDRANT_URL = os.environ.get("QDRANT_URL", "http://localhost:6333")


def _qdrant_reachable() -> bool:
    try:
        QdrantClient(url=QDRANT_URL, timeout=3).get_collections()
        return True
    except Exception:
        return False


pytestmark = [
    pytest.mark.skipif(
        os.environ.get("VECTOR_BACKEND", "memory").lower() != "qdrant",
        reason="VECTOR_BACKEND 未设置为 qdrant：本测试仅验证真实 Qdrant 路径（memory 模式下跳过）",
    ),
    pytest.mark.skipif(
        not _qdrant_reachable(),
        reason=f"真实 Qdrant 不可达（{QDRANT_URL}）：需启动 Qdrant 后运行，未执行不视为通过",
    ),
]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _register_and_upload(client, suffix, doc_text):
    """注册租户 → 建库 → 上传文档（inline 处理，向量写入 Qdrant）。"""
    email = f"it.{suffix}@example.com"
    reg = client.post(
        "/api/auth/register",
        json={"company_name": f"向量隔离{suffix}", "email": email, "password": "password123"},
    )
    assert reg.status_code == 200, reg.text
    token = reg.json()["access_token"]

    me = client.get("/api/auth/me", headers=_auth(token)).json()
    tenant_id = me["tenant"]["id"]

    kb = client.post("/api/kb", json={"name": f"隔离库{suffix}"}, headers=_auth(token))
    assert kb.status_code in (200, 201), kb.text
    kb_id = kb.json()["id"]

    upload = client.post(
        f"/api/kb/{kb_id}/documents",
        files={"file": (f"doc_{suffix}.txt", doc_text.encode("utf-8"), "text/plain")},
        headers=_auth(token),
    )
    assert upload.status_code == 201, upload.text
    doc_id = upload.json()["id"]
    detail = client.get(f"/api/kb/{kb_id}/documents/{doc_id}", headers=_auth(token))
    assert detail.status_code == 200 and detail.json()["status"] == "completed", detail.text
    return {"token": token, "tenant_id": tenant_id, "kb_id": kb_id, "doc_id": doc_id}


class TestQdrantTenantIsolation:
    def test_vector_retrieval_and_tenant_isolation(self, client):
        from app.llm import embed_texts
        from app.vector import get_vector_store

        a = _register_and_upload(
            client, "a", "差旅报销制度：一线城市住宿费标准为每晚 600 元，需提供发票。"
        )
        b = _register_and_upload(
            client, "b", "服务器机房管理制度：机房温度必须控制在 22 摄氏度以内。"
        )

        store = get_vector_store()
        assert store.__class__.__name__ == "QdrantVectorStore", (
            "VECTOR_BACKEND 必须为 qdrant 才能验证本测试"
        )

        query_vec = embed_texts(["一线城市住宿费标准是多少"])[0]

        # 1) 租户 A 向量检索正常返回结果（vector_rank 存在证明走的是向量路径）
        from app.rag import retrieve
        from app.db.session import SessionLocal

        db = SessionLocal()
        try:
            hits_a = retrieve(db, tenant_id=a["tenant_id"], kb_ids=[a["kb_id"]], query="一线城市住宿费标准是多少")
        finally:
            db.close()
        assert hits_a, "租户 A 检索无结果，向量召回异常"
        assert all(h.vector_rank is not None for h in hits_a), "存在无向量排名的结果（疑似关键词降级）"
        assert all(h.kb_id == a["kb_id"] for h in hits_a)
        assert any("600" in h.content for h in hits_a)

        # 2) 向量层直查：租户 A 只能命中自己的 chunk（tenant_id 过滤强制）
        raw_a = store.search(query_vec, tenant_id=a["tenant_id"], kb_ids=[a["kb_id"]], top_k=10)
        assert raw_a, "向量层直查无结果"
        assert all(p.payload["tenant_id"] == a["tenant_id"] for p in raw_a)
        assert all(p.payload["kb_id"] == a["kb_id"] for p in raw_a)

        # 3) 范围过滤：把租户 A 的检索范围限定为"另一个不相关知识库 id"，不得命中 A 自己的文档
        raw_out_of_scope = store.search(
            query_vec, tenant_id=a["tenant_id"], kb_ids=[a["kb_id"] + 100000], top_k=10
        )
        assert raw_out_of_scope == [], "范围外的知识库不应命中任何向量"

        # 4) 租户 B 检索不得命中租户 A 的文档（双向隔离）
        raw_b = store.search(query_vec, tenant_id=b["tenant_id"], kb_ids=[b["kb_id"]], top_k=10)
        assert all(p.payload["tenant_id"] == b["tenant_id"] for p in raw_b)
        assert all(p.payload["document_id"] == b["doc_id"] for p in raw_b)
        b_chunk_ids = {p.chunk_id for p in raw_b}
        a_chunk_ids = {p.chunk_id for p in raw_a}
        assert not (b_chunk_ids & a_chunk_ids), "租户 B 命中了租户 A 的 chunk"

    def test_collection_dim_mismatch_fails_fast(self):
        """Collection 实际维度与配置维度不一致时必须快速失败，而不是写入/检索时报错。

        直接复用测试 Collection（真实维度 = VECTOR_DIM），将 store 配置维度改为错误值，
        验证 _ensure_collection 能检测出服务端真实维度与配置的不一致。
        """
        from app.core.exceptions import AppError
        from app.vector import QdrantVectorStore

        store = QdrantVectorStore()
        store.dim = 8  # 模拟 VECTOR_DIM 配置错误
        with pytest.raises(AppError, match="维度"):
            store._ensure_collection()
