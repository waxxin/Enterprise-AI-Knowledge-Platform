"""阶段四发布一致性测试：确定性 Point ID、版本化发布协议、失败回滚、stale 恢复、旧版本清理。

分层说明：
- FakeStore（记录调用序列）→ 验证业务流程/回滚/复核逻辑；
- 真实 InMemoryVectorStore → 验证清理语义与发布映射；
- 真实 Qdrant 集成验证另行由脚本执行，本文件不冒充。
"""
import io
import threading
from datetime import datetime, timedelta

import pytest

from app.tasks import document_processing as dp
from app.vector import InMemoryVectorStore, StoredPoint, VectorPoint, VectorStore

DIM = 256  # conftest 固定 VECTOR_DIM=256

DOC_TEXT = (
    "员工手册\n\n第一章 总则\n本公司实行标准工时制度，员工每日工作 8 小时。\n\n"
    "第二章 考勤管理\n员工迟到超过 30 分钟按旷工半天处理，请假需提前申请。\n"
).encode("utf-8")

SHORT_TEXT = "员工手册\n\n第二章 考勤管理\n迟到超过 30 分钟按旷工半天处理。\n".encode("utf-8")


def build_point_id(tenant_id, document_id, version, seq):
    return dp.build_point_id(tenant_id, document_id, version, seq)


class FakeStore(VectorStore):
    """记录调用序列的向量后端，用于业务流程/回滚/复核验证。"""

    def __init__(self, fail_upsert=False, fail_cleanup=False,
                 missing_ids=(), wrong_payload_ids=()):
        self.points: dict[str, VectorPoint] = {}
        self.calls: list[str] = []
        self.fail_upsert = fail_upsert
        self.fail_cleanup = fail_cleanup
        self.missing_ids = set(missing_ids)
        self.wrong_payload_ids = set(wrong_payload_ids)

    def upsert(self, points: list[VectorPoint]) -> None:
        self.calls.append("upsert")
        if self.fail_upsert:
            raise RuntimeError("upsert boom")
        for p in points:
            self.points[p.id or f"auto-{len(self.points)}"] = VectorPoint(
                vector=p.vector, payload=dict(p.payload), id=p.id
            )

    def delete_by_document(self, tenant_id: int, document_id: int) -> int:
        self.calls.append("delete_by_document")
        stale = [pid for pid, p in self.points.items()
                 if p.payload.get("tenant_id") == tenant_id
                 and p.payload.get("document_id") == document_id]
        for pid in stale:
            del self.points[pid]
        return len(stale)

    def delete_stale_by_document(self, tenant_id, document_id, keep_version, keep_seq_count) -> int:
        self.calls.append("delete_stale_by_document")
        if self.fail_cleanup:
            raise RuntimeError("cleanup boom")
        stale = [pid for pid, p in self.points.items()
                 if p.payload.get("tenant_id") == tenant_id
                 and p.payload.get("document_id") == document_id
                 and not (p.payload.get("version") == keep_version
                          and isinstance(p.payload.get("seq"), int)
                          and 0 <= p.payload["seq"] < keep_seq_count)]
        for pid in stale:
            del self.points[pid]
        return len(stale)

    def fetch_points(self, ids, *, with_vectors=False):
        self.calls.append("fetch_points")
        out = []
        for pid in ids:
            if pid in self.missing_ids or pid not in self.points:
                continue
            p = self.points[pid]
            payload = dict(p.payload)
            if pid in self.wrong_payload_ids:
                payload["chunk_id"] = (payload.get("chunk_id") or 0) + 999999
            out.append(StoredPoint(id=pid, payload=payload,
                                   vector=list(p.vector) if with_vectors else None))
        return out

    def count_points(self, tenant_id, document_id, version) -> int:
        self.calls.append("count_points")
        return sum(1 for p in self.points.values()
                   if p.payload.get("tenant_id") == tenant_id
                   and p.payload.get("document_id") == document_id
                   and p.payload.get("version") == version)

    def search(self, vector, *, tenant_id, kb_ids, top_k=5):
        return []


def _vec():
    return [0.5] * DIM


def _seed_points(store, tenant_id, doc_id, version, count, seq_start=0):
    pts = store.points if hasattr(store, "points") else store._points  # FakeStore/InMemory
    for i in range(seq_start, seq_start + count):
        pid = build_point_id(tenant_id, doc_id, version, i)
        pts[pid] = VectorPoint(
            id=pid, vector=_vec(),
            payload={"tenant_id": tenant_id, "kb_id": 1, "document_id": doc_id,
                     "chunk_id": 900000 + i, "version": version, "seq": i})


def _setup_doc(version=1, status="processing", content=DOC_TEXT, live_chunks=0):
    from app.db.session import SessionLocal
    from app.models.kb import Chunk, Document, DocumentVersion
    from app.storage import get_storage

    s = SessionLocal()
    try:
        filename = f"pub-{version}-{datetime.utcnow().timestamp()}.txt"
        doc = Document(tenant_id=1, kb_id=1, title="发布测试", filename=filename,
                       file_ext=".txt", file_size=len(content), version=version,
                       status=status, created_by_user_id=1)
        s.add(doc)
        s.flush()
        file_key = f"tenant/1/kb/1/publish-{doc.id}.txt"
        get_storage().save(file_key, content)
        v = DocumentVersion(tenant_id=1, document_id=doc.id, version=version,
                            file_key=file_key, file_size=len(content), status=status,
                            created_by_user_id=1)
        s.add(v)
        s.flush()
        for i in range(live_chunks):
            s.add(Chunk(tenant_id=1, document_id=doc.id, version=version, seq=i,
                        content=f"存活块 {i}", point_id=f"live-{version}-{i}"))
        s.commit()
        return doc.id, v.id
    finally:
        s.close()


def _add_version_row(doc_id, version, content=DOC_TEXT):
    from app.db.session import SessionLocal
    from app.models.kb import DocumentVersion
    from app.storage import get_storage

    s = SessionLocal()
    try:
        file_key = f"tenant/1/kb/1/publish-v{version}-{doc_id}.txt"
        get_storage().save(file_key, content)
        v = DocumentVersion(tenant_id=1, document_id=doc_id, version=version,
                            file_key=file_key, status="processing", created_by_user_id=1)
        s.add(v)
        s.commit()
        return v.id
    finally:
        s.close()


@pytest.fixture
def fake_store(monkeypatch):
    store = FakeStore()
    monkeypatch.setattr(dp, "get_vector_store", lambda: store)
    return store


@pytest.fixture
def fake_embed(monkeypatch):
    monkeypatch.setattr(dp, "embed_texts", lambda texts: [_vec() for _ in texts])


# ---------------- 1-3：确定性 ID 与 VectorPoint 双后端 ----------------
class TestPointId:
    def test_uuid5_stable_and_version_distinct(self):
        a = build_point_id(1, 10, 1, 0)
        assert a == build_point_id(1, 10, 1, 0)  # 同键稳定
        assert len(a) == 32
        assert build_point_id(1, 10, 2, 0) != a  # 版本不同
        assert build_point_id(2, 10, 1, 0) != a  # 租户不同
        assert build_point_id(1, 11, 1, 0) != a  # 文档不同
        assert build_point_id(1, 10, 1, 1) != a  # seq 不同

    def test_vectorpoint_id_passthrough_memory(self):
        store = InMemoryVectorStore()
        pid = build_point_id(1, 1, 1, 0)
        store.upsert([VectorPoint(id=pid, vector=_vec(), payload={"seq": 0})])
        assert list(store._points.keys()) == [pid]
        store.upsert([VectorPoint(id=pid, vector=_vec(), payload={"seq": 0, "chunk_id": 7})])
        assert len(store._points) == 1  # 同 ID 幂等覆盖
        got = store.fetch_points([pid], with_vectors=True)[0]
        assert got.payload["chunk_id"] == 7 and len(got.vector) == DIM

    def test_vectorpoint_no_id_keeps_compat(self):
        store = InMemoryVectorStore()
        store.upsert([VectorPoint(vector=_vec(), payload={"a": 1})])
        store.upsert([VectorPoint(vector=_vec(), payload={"b": 2})])
        assert len(store._points) == 2  # 无 id：随机 ID，保持旧行为


# ---------------- 4-7：失败路径 ----------------
class TestFailurePaths:
    def test_embedding_failure_keeps_old(self, fake_store):
        doc_id, _ = _setup_doc(version=1, status="completed", live_chunks=2)
        _seed_points(fake_store, 1, doc_id, 1, 2)
        v2 = _add_version_row(doc_id, 2)
        # 模拟上传事务已提交：doc.version 推进到 2（本任务是当前版本）
        s0 = dp.SessionLocal()
        s0.query(dp.Document).filter_by(id=doc_id).update({"version": 2})
        s0.commit()
        s0.close()

        monkey = pytest.MonkeyPatch()
        monkey.setattr(dp, "embed_texts",
                       lambda t: (_ for _ in ()).throw(RuntimeError("embed boom")))
        try:
            dp.process_document(doc_id, v2, 1)
        finally:
            monkey.undo()

        # 失败分支会以「存活版本」为 keep 做一次定向清理（旧点全部命中 keep，无删除）
        assert fake_store.calls == ["delete_stale_by_document"]
        assert len(fake_store.points) == 2  # 旧点完好
        s = dp.SessionLocal()
        assert s.get(dp.Document, doc_id).status == "failed"
        assert s.query(dp.Chunk).filter_by(document_id=doc_id).count() == 2
        s.close()

    def test_upsert_failure_rollback(self, fake_store, fake_embed):
        doc_id, v_id = _setup_doc(version=1, status="completed", live_chunks=2)
        _seed_points(fake_store, 1, doc_id, 1, 2)
        fake_store.fail_upsert = True
        dp.process_document(doc_id, v_id, 1)

        assert "upsert" in fake_store.calls
        assert "delete_by_document" not in fake_store.calls  # 旧向量未被先删
        assert len(fake_store.points) == 2  # 失败清理以存活版本为 keep，旧点保留
        s = dp.SessionLocal()
        doc = s.get(dp.Document, doc_id)
        assert doc.status == "failed" and doc.version == 1
        assert s.query(dp.Chunk).filter_by(document_id=doc_id).count() == 2
        s.close()

    def test_verify_missing_id_blocks_publish(self, fake_store, fake_embed):
        doc_id, v_id = _setup_doc(version=1, status="completed", live_chunks=1)
        _seed_points(fake_store, 1, doc_id, 1, 1)
        fake_store.missing_ids = {build_point_id(1, doc_id, 1, 0)}
        dp.process_document(doc_id, v_id, 1)
        s = dp.SessionLocal()
        assert s.get(dp.Document, doc_id).status == "failed"
        assert s.query(dp.Chunk).filter_by(document_id=doc_id).count() == 1
        s.close()

    def test_verify_payload_mismatch_blocks_publish(self, fake_store, fake_embed):
        doc_id, v_id = _setup_doc(version=1, status="processing")
        fake_store.wrong_payload_ids = {build_point_id(1, doc_id, 1, 0)}
        dp.process_document(doc_id, v_id, 1)
        s = dp.SessionLocal()
        assert s.get(dp.Document, doc_id).status == "failed"
        assert "delete_by_document" not in fake_store.calls
        s.close()


# ---------------- 8：正常发布映射 ----------------
class TestNormalPublish:
    def test_publish_mapping_consistent(self, fake_store, fake_embed):
        doc_id, v_id = _setup_doc(version=1, status="processing")
        dp.process_document(doc_id, v_id, 1)

        assert "delete_by_document" not in fake_store.calls
        assert fake_store.calls.count("upsert") == 1
        s = dp.SessionLocal()
        rows = s.query(dp.Chunk).filter_by(document_id=doc_id).all()
        assert len(rows) == len(fake_store.points)
        for r in rows:
            p = fake_store.points[r.point_id]
            assert p.payload["chunk_id"] == r.id
            assert p.payload["version"] == 1
            assert p.payload["seq"] == r.seq
            assert p.payload["tenant_id"] == 1
        assert s.get(dp.Document, doc_id).status == "completed"
        s.close()


# ---------------- 9-10：旧任务保护 ----------------
class TestStaleTask:
    def test_superseded_task_aborts_safely(self, fake_store, fake_embed):
        doc_id, _ = _setup_doc(version=2, status="processing", live_chunks=2)
        _seed_points(fake_store, 1, doc_id, 2, 2)  # 新任务已发布的点
        old_v_id = _add_version_row(doc_id, 1)
        dp.process_document(doc_id, old_v_id, 1)

        s = dp.SessionLocal()
        assert s.get(dp.Document, doc_id).status == "processing"  # 未被旧任务改写
        assert all(r.version == 2
                   for r in s.query(dp.Chunk).filter_by(document_id=doc_id).all())
        s.close()
        versions = {p.payload["version"] for p in fake_store.points.values()}
        assert versions == {2}  # 旧任务点被定向清理，新版本点保留

    def test_old_task_failure_no_status_override(self, fake_store, fake_embed):
        doc_id, _ = _setup_doc(version=2, status="processing", live_chunks=1)
        old_v_id = _add_version_row(doc_id, 1)
        fake_store.fail_upsert = True
        dp.process_document(doc_id, old_v_id, 1)

        s = dp.SessionLocal()
        assert s.get(dp.Document, doc_id).status == "processing"
        assert s.query(dp.DocumentVersion).get(old_v_id).status == "processing"
        s.close()


# ---------------- 11-12：stale processing 恢复 ----------------
class TestStaleProcessing:
    def _force_processing(self, doc_id, age_seconds=0):
        s = dp.SessionLocal()
        doc = s.get(dp.Document, doc_id)
        ver = s.query(dp.DocumentVersion).filter_by(
            document_id=doc_id, version=doc.version).first()
        doc.status = "processing"
        ver.status = "processing"
        ver.updated_at = datetime.utcnow() - timedelta(seconds=age_seconds)
        s.commit()
        s.close()

    def test_fresh_processing_not_stale(self):
        from app.services.document_service import _processing_stale
        doc_id, _ = _setup_doc(version=1, status="completed")
        self._force_processing(doc_id, age_seconds=10)
        s = dp.SessionLocal()
        doc = s.get(dp.Document, doc_id)
        ver = s.query(dp.DocumentVersion).filter_by(document_id=doc_id).first()
        assert _processing_stale(doc, ver) is False
        s.close()

    def test_stale_requires_both_processing(self):
        from app.services.document_service import _processing_stale
        doc_id, _ = _setup_doc(version=1, status="completed")
        self._force_processing(doc_id, age_seconds=99999)
        s = dp.SessionLocal()
        doc = s.get(dp.Document, doc_id)
        ver = s.query(dp.DocumentVersion).filter_by(document_id=doc_id).first()
        assert _processing_stale(doc, ver) is True  # 双 processing + 超时
        doc.status = "completed"
        assert _processing_stale(doc, ver) is False  # doc 非 processing
        doc.status = "processing"
        ver.status = "completed"
        assert _processing_stale(doc, ver) is False  # version 非 processing
        s.close()

    def test_stale_processing_allows_retry_api(self, client):
        reg = client.post("/api/auth/register", json={
            "company_name": "星云发布", "email": "pub@x.com", "password": "password123"})
        token = reg.json()["access_token"]
        kb = client.post("/api/kb", json={"name": "发布库"},
                         headers={"Authorization": f"Bearer {token}"}).json()
        up = client.post(
            f"/api/kb/{kb['id']}/documents",
            files={"file": ("手册.txt", io.BytesIO(SHORT_TEXT), "text/plain")},
            headers={"Authorization": f"Bearer {token}"},
        ).json()
        assert up["status"] == "completed"
        self._force_processing(up["id"], age_seconds=0)
        resp = client.post(f"/api/kb/{kb['id']}/documents/{up['id']}/retry",
                           headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code in (400, 422)  # 未超时拒绝
        s = dp.SessionLocal()
        s.query(dp.DocumentVersion).filter_by(document_id=up["id"]).update(
            {"updated_at": datetime.utcnow() - timedelta(seconds=1900)})
        s.commit()
        s.close()
        resp = client.post(f"/api/kb/{kb['id']}/documents/{up['id']}/retry",
                           headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "completed"

    def test_stale_processing_allows_reupload_api(self, client):
        reg = client.post("/api/auth/register", json={
            "company_name": "星云重传", "email": "reup@x.com", "password": "password123"})
        token = reg.json()["access_token"]
        kb = client.post("/api/kb", json={"name": "重传库"},
                         headers={"Authorization": f"Bearer {token}"}).json()
        up = client.post(
            f"/api/kb/{kb['id']}/documents",
            files={"file": ("手册.txt", io.BytesIO(SHORT_TEXT), "text/plain")},
            headers={"Authorization": f"Bearer {token}"},
        ).json()
        self._force_processing(up["id"], age_seconds=1900)
        resp = client.post(
            f"/api/kb/{kb['id']}/documents",
            files={"file": ("手册.txt", io.BytesIO(DOC_TEXT), "text/plain")},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["version"] == 2


# ---------------- 13-15、18：清理语义（真实 InMemory 后端） ----------------
class TestCleanupSemantics:
    def _memory_setup(self, monkeypatch, content, live_chunks=0, version=1, status="processing"):
        store = InMemoryVectorStore()
        monkeypatch.setattr(dp, "get_vector_store", lambda: store)
        monkeypatch.setattr(dp, "embed_texts", lambda texts: [_vec() for _ in texts])
        doc_id, v_id = _setup_doc(version=version, status=status,
                                  content=content, live_chunks=live_chunks)
        if live_chunks:
            _seed_points(store, 1, doc_id, version, live_chunks)
        return store, doc_id, v_id

    def test_shrunk_version_cleans_extra_seq(self, monkeypatch):
        store, doc_id, _ = self._memory_setup(monkeypatch, DOC_TEXT, live_chunks=2)
        assert len(store._points) == 2
        s = dp.SessionLocal()
        s.query(dp.Chunk).filter_by(document_id=doc_id).delete()
        s.query(dp.DocumentVersion).filter_by(document_id=doc_id).update({"version": 2})
        s.query(dp.Document).filter_by(id=doc_id).update({"version": 2})
        s.commit()
        v_id = s.query(dp.DocumentVersion).filter_by(document_id=doc_id).first().id
        s.close()
        from app.storage import get_storage
        get_storage().save(f"tenant/1/kb/1/publish-{doc_id}.txt", SHORT_TEXT)

        dp.process_document(doc_id, v_id, 1)

        s = dp.SessionLocal()
        rows = s.query(dp.Chunk).filter_by(document_id=doc_id).all()
        s.close()
        assert len(rows) == 1 and len(store._points) == 1
        assert rows[0].point_id in store._points
        assert store._points[rows[0].point_id].payload["version"] == 2

    def test_zero_keep_count_cleans_all(self):
        store = InMemoryVectorStore()
        _seed_points(store, 1, 99, 1, 3)
        _seed_points(store, 1, 99, 2, 2, seq_start=5)
        deleted = store.delete_stale_by_document(1, 99, keep_version=2, keep_seq_count=0)
        assert len(store._points) == 0  # keep_count=0 → 全部清理
        assert deleted == 5

    def test_cleanup_failure_keeps_completed(self, monkeypatch, caplog):
        store, doc_id, v_id = self._memory_setup(monkeypatch, DOC_TEXT)

        def boom(*a, **kw):
            raise RuntimeError("cleanup boom")
        monkeypatch.setattr(store, "delete_stale_by_document", boom)
        import logging
        with caplog.at_level("ERROR", logger="app.tasks.document"):
            dp.process_document(doc_id, v_id, 1)
        s = dp.SessionLocal()
        assert s.get(dp.Document, doc_id).status == "completed"  # 发布不受影响
        s.close()
        assert any("DOC_STALE_CLEANUP_FAILED" in r.message for r in caplog.records)

    def test_cleanup_isolation(self):
        store = InMemoryVectorStore()
        _seed_points(store, 1, 100, 1, 2)   # 本文档旧版本
        _seed_points(store, 1, 200, 1, 2)   # 其他文档
        _seed_points(store, 2, 100, 1, 2)   # 其他租户（同文档号）
        store.delete_stale_by_document(1, 100, keep_version=9, keep_seq_count=0)
        assert len(store._points) == 4  # 其他租户/文档数据不受影响
        assert all(not (p.payload["document_id"] == 100 and p.payload["tenant_id"] == 1)
                   for p in store._points.values())


# ---------------- 16：重复处理 ID 稳定 ----------------
class TestIdempotency:
    def test_repeat_processing_same_ids(self, fake_store, fake_embed):
        doc_id, v_id = _setup_doc(version=1, status="completed")
        dp.process_document(doc_id, v_id, 1)
        ids_first = set(fake_store.points.keys())
        dp.process_document(doc_id, v_id, 1)
        assert set(fake_store.points.keys()) == ids_first  # ID 集合稳定
        assert len(fake_store.points) == len(ids_first)    # 点数不增


# ---------------- 17：并发/重复任务串行化 ----------------
class TestConcurrency:
    def test_duplicate_task_converges(self, monkeypatch):
        store = InMemoryVectorStore()
        monkeypatch.setattr(dp, "get_vector_store", lambda: store)
        monkeypatch.setattr(dp, "embed_texts", lambda texts: [_vec() for _ in texts])
        doc_id, v_id = _setup_doc(version=1, status="processing")

        errors = []

        def run():
            try:
                dp.process_document(doc_id, v_id, 1)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=run) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert errors == []
        s = dp.SessionLocal()
        rows = s.query(dp.Chunk).filter_by(document_id=doc_id).all()
        s.close()
        assert len(rows) == len(store._points)
        for r in rows:
            p = store._points[r.point_id]
            assert p.payload["chunk_id"] == r.id  # 最终 DB 与向量映射一致
