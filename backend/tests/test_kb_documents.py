"""阶段四测试：知识库 CRUD、文档上传→解析→切分→向量化、版本、重试、清理、隔离。"""
import io

import pytest


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def workspace(client):
    """企业 C 管理员 + 知识库。"""
    reg = client.post(
        "/api/auth/register",
        json={"company_name": "星云科技C", "email": "admin@c.com", "password": "password123"},
    )
    assert reg.status_code == 200, reg.text
    token = reg.json()["access_token"]

    kb = client.post(
        "/api/kb",
        json={"name": "制度文档库", "description": "企业制度", "category": "制度"},
        headers=_auth(token),
    )
    assert kb.status_code == 201, kb.text
    return {"token": token, "kb_id": kb.json()["id"]}


@pytest.fixture(scope="module")
def other_workspace(client):
    reg = client.post(
        "/api/auth/register",
        json={"company_name": "星云科技D", "email": "admin@d.com", "password": "password123"},
    )
    assert reg.status_code == 200, reg.text
    return {"token": reg.json()["access_token"]}


TXT_CONTENT = (
    "员工手册\n\n"
    "第一章 总则\n"
    "本公司实行标准工时制度，员工每日工作 8 小时，每周工作 5 天。\n"
    "员工应遵守公司各项规章制度，爱护公司财产。\n\n"
    "第二章 考勤管理\n"
    "员工需通过考勤系统打卡，迟到超过 30 分钟按旷工半天处理。\n"
    "请假需提前在系统中提交申请，由直属主管审批。\n"
).encode("utf-8")


class TestKnowledgeBase:
    def test_create_list_detail(self, client, workspace):
        items = client.get("/api/kb", headers=_auth(workspace["token"])).json()["items"]
        assert any(k["name"] == "制度文档库" for k in items)
        assert items[0]["document_count"] == 0

        detail = client.get(f"/api/kb/{workspace['kb_id']}", headers=_auth(workspace["token"])).json()
        assert detail["stats"]["documents"] == 0

    def test_duplicate_name_rejected(self, client, workspace):
        resp = client.post(
            "/api/kb", json={"name": "制度文档库"}, headers=_auth(workspace["token"])
        )
        assert resp.status_code == 409

    def test_employee_cannot_create_kb(self, client, workspace):
        inv = client.post(
            "/api/org/invitations",
            json={"email": "reader@c.com"},
            headers=_auth(workspace["token"]),
        ).json()
        emp = client.post(
            "/api/auth/invitations/accept",
            json={"token": inv["invite_token"], "password": "password123"},
        ).json()["access_token"]
        # 普通员工有 kb:read，无 kb:write
        assert client.get("/api/kb", headers=_auth(emp)).status_code == 200
        assert (
            client.post("/api/kb", json={"name": "员工私建"}, headers=_auth(emp)).status_code == 403
        )


class TestDocumentPipeline:
    def test_upload_and_process(self, client, workspace):
        resp = client.post(
            f"/api/kb/{workspace['kb_id']}/documents",
            files={"file": ("员工手册.txt", io.BytesIO(TXT_CONTENT), "text/plain")},
            headers=_auth(workspace["token"]),
        )
        assert resp.status_code == 201, resp.text
        doc = resp.json()
        assert doc["status"] == "completed"

        detail = client.get(
            f"/api/kb/{workspace['kb_id']}/documents/{doc['id']}",
            headers=_auth(workspace["token"]),
        ).json()
        assert detail["chunk_count"] > 0
        assert detail["versions"][0]["status"] == "completed"

        # 向量已入库，可在租户 + 知识库范围内检索
        from app.llm import embed_texts
        from app.vector import get_vector_store

        me = client.get("/api/auth/me", headers=_auth(workspace["token"])).json()
        hits = get_vector_store().search(
            embed_texts(["迟到如何处理"])[0],
            tenant_id=me["tenant"]["id"],
            kb_ids=[workspace["kb_id"]],
            top_k=3,
        )
        assert hits, "向量检索应有结果"
        assert all(h.kb_id == workspace["kb_id"] for h in hits)

    def test_upload_unsupported_format(self, client, workspace):
        resp = client.post(
            f"/api/kb/{workspace['kb_id']}/documents",
            files={"file": ("恶意.exe", io.BytesIO(b"MZ"), "application/octet-stream")},
            headers=_auth(workspace["token"]),
        )
        assert resp.status_code == 422

    def test_reupload_creates_new_version(self, client, workspace):
        new_content = TXT_CONTENT + "补充：年假按工龄计算。\n".encode("utf-8")
        resp = client.post(
            f"/api/kb/{workspace['kb_id']}/documents",
            files={"file": ("员工手册.txt", io.BytesIO(new_content), "text/plain")},
            headers=_auth(workspace["token"]),
        )
        assert resp.status_code == 201
        detail = client.get(
            f"/api/kb/{workspace['kb_id']}/documents/{resp.json()['id']}",
            headers=_auth(workspace["token"]),
        ).json()
        assert detail["version"] == 2
        assert len(detail["versions"]) == 2

    def test_failed_processing_and_retry(self, client, workspace, monkeypatch):
        import app.tasks.document_processing as pipeline

        def _boom(texts):
            raise RuntimeError("模型服务不可用")

        monkeypatch.setattr(pipeline, "embed_texts", _boom)
        resp = client.post(
            f"/api/kb/{workspace['kb_id']}/documents",
            files={"file": ("考勤制度.txt", io.BytesIO(TXT_CONTENT), "text/plain")},
            headers=_auth(workspace["token"]),
        )
        assert resp.status_code == 201
        doc_id = resp.json()["id"]
        detail = client.get(
            f"/api/kb/{workspace['kb_id']}/documents/{doc_id}", headers=_auth(workspace["token"])
        ).json()
        assert detail["status"] == "failed"
        assert "模型服务不可用" in detail["error_message"]

        monkeypatch.undo()
        retry = client.post(
            f"/api/kb/{workspace['kb_id']}/documents/{doc_id}/retry",
            headers=_auth(workspace["token"]),
        )
        assert retry.status_code == 200
        detail = client.get(
            f"/api/kb/{workspace['kb_id']}/documents/{doc_id}", headers=_auth(workspace["token"])
        ).json()
        assert detail["status"] == "completed"

    def test_download(self, client, workspace):
        docs = client.get(
            f"/api/kb/{workspace['kb_id']}/documents", headers=_auth(workspace["token"])
        ).json()["items"]
        doc_id = docs[0]["id"]
        resp = client.get(
            f"/api/kb/{workspace['kb_id']}/documents/{doc_id}/download",
            headers=_auth(workspace["token"]),
        )
        assert resp.status_code == 200
        assert resp.content


class TestIsolationAndCleanup:
    def test_cross_tenant_kb_invisible(self, client, workspace, other_workspace):
        # D 看不到 C 的知识库
        items = client.get("/api/kb", headers=_auth(other_workspace["token"])).json()["items"]
        assert all(k["id"] != workspace["kb_id"] for k in items)

        # D 无法读取、无法上传、无法删除
        assert (
            client.get(f"/api/kb/{workspace['kb_id']}", headers=_auth(other_workspace["token"])).status_code
            == 404
        )
        resp = client.post(
            f"/api/kb/{workspace['kb_id']}/documents",
            files={"file": ("入侵.txt", io.BytesIO(b"x"), "text/plain")},
            headers=_auth(other_workspace["token"]),
        )
        assert resp.status_code == 404

        docs = client.get(
            f"/api/kb/{workspace['kb_id']}/documents", headers=_auth(workspace["token"])
        ).json()["items"]
        resp = client.delete(
            f"/api/kb/{workspace['kb_id']}/documents/{docs[0]['id']}",
            headers=_auth(other_workspace["token"]),
        )
        assert resp.status_code == 404

    def test_delete_document_cleans_chunks_and_vectors(self, client, workspace):
        from app.models.kb import Chunk, Document
        from app.tasks import document_processing  # noqa: F401
        from app.db.session import SessionLocal
        from app.vector import get_vector_store

        resp = client.post(
            f"/api/kb/{workspace['kb_id']}/documents",
            files={"file": ("待删除.csv", io.BytesIO("编号,部门\n1,人力资源部\n".encode("utf-8")), "text/csv")},
            headers=_auth(workspace["token"]),
        )
        doc_id = resp.json()["id"]

        me = client.get("/api/auth/me", headers=_auth(workspace["token"])).json()
        tenant_id = me["tenant"]["id"]

        store = get_vector_store()
        from app.llm import embed_texts

        before = store.search(
            embed_texts(["人力资源部"])[0], tenant_id=tenant_id, kb_ids=[workspace["kb_id"]], top_k=20
        )
        assert any(h.document_id == doc_id for h in before)

        assert (
            client.delete(
                f"/api/kb/{workspace['kb_id']}/documents/{doc_id}",
                headers=_auth(workspace["token"]),
            ).status_code
            == 200
        )

        after = store.search(
            embed_texts(["人力资源部"])[0], tenant_id=tenant_id, kb_ids=[workspace["kb_id"]], top_k=20
        )
        assert all(h.document_id != doc_id for h in after)

        db = SessionLocal()
        try:
            assert db.query(Chunk).filter(Chunk.document_id == doc_id).count() == 0
            assert db.query(Document).filter(Document.id == doc_id).first() is None
        finally:
            db.close()


class TestParsers:
    def test_text_and_csv_parsing(self):
        from app.parsing import parse_document

        assert "员工手册" in parse_document("a.txt", TXT_CONTENT)
        csv_bytes = "姓名,部门\n张三,技术部\n".encode("utf-8")
        assert "技术部" in parse_document("a.csv", csv_bytes)

    def test_chunking_overlap(self):
        from app.parsing.chunking import split_chunks

        text = "\n".join([f"第{i}段内容，这是一段用于测试切分的中文文本。" for i in range(50)])
        chunks = split_chunks(text, chunk_size=100, overlap=20)
        assert len(chunks) > 1
        assert all(len(c) <= 200 for c in chunks)
        assert "第0段" in chunks[0]
