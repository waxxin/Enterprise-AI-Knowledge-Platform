"""运维脚本测试：备份/恢复往返、损坏检测、种子数据幂等。"""
import os
import sqlite3
import subprocess
import sys

import pytest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BACKEND, "scripts"))

import backup as backup_mod  # noqa: E402


def _make_db(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT)")
    conn.executemany(
        "INSERT INTO users (email) VALUES (?)",
        [("a@example.com",), ("b@example.com",)],
    )
    conn.execute("CREATE TABLE knowledge_bases (id INTEGER PRIMARY KEY, name TEXT)")
    conn.execute("INSERT INTO knowledge_bases (name) VALUES ('制度库')")
    conn.commit()
    conn.close()


def _count(path, table):
    conn = sqlite3.connect(path)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


def test_backup_restore_roundtrip(tmp_path):
    db_path = tmp_path / "app.db"
    _make_db(db_path)
    storage = tmp_path / "files"
    (storage / "tenant" / "1").mkdir(parents=True)
    (storage / "tenant" / "1" / "doc.txt").write_text("hello", encoding="utf-8")

    out = tmp_path / "backup"
    manifest = backup_mod.backup(
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_dir=str(storage),
        output_dir=str(out),
    )
    assert manifest["database"]["kind"] == "sqlite"
    assert manifest["counts"]["users"] == 2
    assert manifest["counts"]["knowledge_bases"] == 1
    assert manifest["storage"]["files"] == 1
    assert backup_mod.verify(str(out))["database"]["sha256"] == manifest["database"]["sha256"]

    # 模拟数据被误删
    conn = sqlite3.connect(db_path)
    conn.execute("DELETE FROM users")
    conn.commit()
    conn.close()
    (storage / "tenant" / "1" / "doc.txt").unlink()

    backup_mod.restore(
        backup_dir=str(out),
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_dir=str(storage),
        force=True,
    )
    assert _count(db_path, "users") == 2
    assert (storage / "tenant" / "1" / "doc.txt").read_text(encoding="utf-8") == "hello"
    # 覆盖前保留 .bak
    assert list(tmp_path.glob("app.db.pre-restore-*.bak"))


def test_restore_requires_force(tmp_path):
    db_path = tmp_path / "app.db"
    _make_db(db_path)
    out = tmp_path / "backup"
    backup_mod.backup(
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_dir=str(tmp_path / "files"),
        output_dir=str(out),
        include_files=False,
    )
    with pytest.raises(backup_mod.BackupError):
        backup_mod.restore(
            backup_dir=str(out),
            database_url=f"sqlite:///{db_path.as_posix()}",
            storage_dir=str(tmp_path / "files"),
            force=False,
        )


def test_verify_detects_tampering(tmp_path):
    db_path = tmp_path / "app.db"
    _make_db(db_path)
    out = tmp_path / "backup"
    backup_mod.backup(
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_dir=str(tmp_path / "files"),
        output_dir=str(out),
        include_files=False,
    )
    target = out / "db.sqlite3"
    target.write_bytes(target.read_bytes() + b"corrupted")

    with pytest.raises(backup_mod.BackupError, match="校验失败"):
        backup_mod.verify(str(out))


def test_backup_refuses_non_empty_dir(tmp_path):
    db_path = tmp_path / "app.db"
    _make_db(db_path)
    out = tmp_path / "backup"
    out.mkdir()
    (out / "old.txt").write_text("x", encoding="utf-8")

    with pytest.raises(backup_mod.BackupError, match="非空"):
        backup_mod.backup(
            database_url=f"sqlite:///{db_path.as_posix()}",
            storage_dir=str(tmp_path / "files"),
            output_dir=str(out),
        )


def test_seed_demo_idempotent(tmp_path):
    db_path = tmp_path / "seed.db"
    storage = tmp_path / "files"
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
            "LOCAL_STORAGE_DIR": str(storage),
            "STORAGE_BACKEND": "local",
            "VECTOR_BACKEND": "memory",
            "TASK_DISPATCH": "inline",
            "LLM_PROVIDER": "demo",
            "EMBEDDING_PROVIDER": "demo",
            "SECRET_KEY": "seed-test-secret",
            "ENV": "dev",
        }
    )
    cmd = [sys.executable, "scripts/seed_demo.py"]
    first = subprocess.run(
        cmd, cwd=BACKEND, env=env, capture_output=True, text=True, timeout=240
    )
    assert first.returncode == 0, first.stderr[-2000:]
    assert "模拟企业数据已生成" in first.stdout

    assert _count(db_path, "knowledge_bases") == 4
    assert _count(db_path, "documents") == 8
    assert _count(db_path, "chunks") >= 8
    assert _count(db_path, "messages") > 0
    assert _count(db_path, "agent_runs") == 5
    assert _count(db_path, "audit_logs") >= 5
    # 数据库知识源必建；API 示例在离线环境（DNS 不可用）会跳过
    assert _count(db_path, "data_sources") >= 1
    conn = sqlite3.connect(db_path)
    try:
        enabled = conn.execute(
            "SELECT COUNT(*) FROM data_sources WHERE agent_enabled = 1"
        ).fetchone()[0]
    finally:
        conn.close()
    assert enabled == 1

    second = subprocess.run(
        cmd, cwd=BACKEND, env=env, capture_output=True, text=True, timeout=240
    )
    assert second.returncode == 0, second.stderr[-2000:]
    assert "SKIP" in second.stdout
    assert _count(db_path, "knowledge_bases") == 4
