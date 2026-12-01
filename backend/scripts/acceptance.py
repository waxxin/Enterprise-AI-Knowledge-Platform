"""全链路验收：独立临时环境 + 真实 uvicorn + HTTP 端到端检查。

用法（在 backend 目录下）：
    python scripts/acceptance.py
    python scripts/acceptance.py --keep    # 保留临时目录便于排查

覆盖链路：
健康检查 → 注册 → 建库/上传/解析 → 流式问答（引用）→ 数据库知识源（脱敏/只读）
→ Agent（工具开放/SSE 轨迹）→ 运营分析 → 审计日志 → 权限（成员 403）
→ 备份/校验/恢复

不依赖 Docker / 外部模型：使用 SQLite + 内存向量 + 本地存储 + demo 模型。
验收通过退出码 0，任一失败退出码 1。
"""
from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

DOC_TEXT = (
    "差旅与费用报销制度\n\n"
    "第一条 住宿标准：一线城市住宿费每晚不超过 600 元，二线城市不超过 400 元。\n"
    "第二条 交通标准：优先选择高铁二等座或经济舱。\n"
    "第三条 餐补：出差期间餐补按每人每天 120 元包干发放。\n"
    "第四条 审批流程：返回后 15 个工作日内提交报销单，经直属主管与财务双重审批。\n"
).encode("utf-8")

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str):
    """装饰器式断言：记录结果并打印，不中断后续检查。"""

    def wrapper(fn):
        try:
            detail = fn()
            RESULTS.append((name, True, str(detail or "")))
            print(f"[PASS] {name} — {detail or ''}")
        except Exception as exc:  # noqa: BLE001
            RESULTS.append((name, False, str(exc)))
            print(f"[FAIL] {name} — {exc}")
        return fn

    return wrapper


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        event, data = "", ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data = line[5:].strip()
        if event:
            events.append((event, json.loads(data) if data else {}))
    return events


def _prepare_env(tmp: str) -> str:
    db_path = os.path.join(tmp, "acceptance.db")
    storage = os.path.join(tmp, "files")
    os.makedirs(os.path.join(storage, "datasources"), exist_ok=True)
    os.environ.update(
        {
            "DATABASE_URL": f"sqlite:///{db_path.replace(os.sep, '/')}",
            "LOCAL_STORAGE_DIR": storage,
            "ENV": "dev",
            "DEPLOYMENT_MODE": "saas",
            "SECRET_KEY": "acceptance-secret-key",
            "STORAGE_BACKEND": "local",
            "VECTOR_BACKEND": "memory",
            "TASK_DISPATCH": "inline",
            "LLM_PROVIDER": "demo",
            "EMBEDDING_PROVIDER": "demo",
            "SSRF_ALLOW_PRIVATE": "false",
        }
    )
    from app.core.config import get_settings

    get_settings.cache_clear()
    from app.storage import reset_storage

    reset_storage()
    return db_path


def _migrate() -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(os.path.join(BASE_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BASE_DIR, "alembic"))
    command.upgrade(cfg, "head")


def _start_server(port: int):
    import uvicorn

    from app.main import create_app

    app = create_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    if not server.started:
        raise RuntimeError("服务启动超时")
    return server, thread


def run_checks(base_url: str, tmp: str) -> None:
    import httpx

    client = httpx.Client(base_url=base_url, timeout=60.0)
    state: dict = {}

    def auth(token: str) -> dict:
        return {"Authorization": f"Bearer {token}"}

    @check("健康检查")
    def _health():
        resp = client.get("/api/health")
        assert resp.status_code == 200, resp.text
        return resp.json()

    @check("实例配置")
    def _config():
        resp = client.get("/api/system/config")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data.get("deployment_mode") == "saas", data
        return f"mode={data.get('deployment_mode')}"

    @check("企业注册")
    def _register():
        resp = client.post(
            "/api/auth/register",
            json={"company_name": "验收企业", "email": "accept@example.com", "password": "password123"},
        )
        assert resp.status_code == 200, resp.text
        state["token"] = resp.json()["access_token"]
        return "admin token 获取成功"

    @check("创建知识库与文档解析")
    def _kb_upload():
        kb = client.post(
            "/api/kb", json={"name": "验收制度库"}, headers=auth(state["token"])
        )
        assert kb.status_code in (200, 201), kb.text
        state["kb_id"] = kb.json()["id"]
        upload = client.post(
            f"/api/kb/{state['kb_id']}/documents",
            files={"file": ("差旅制度.txt", io.BytesIO(DOC_TEXT), "text/plain")},
            headers=auth(state["token"]),
        )
        assert upload.status_code == 201, upload.text
        doc_id = upload.json()["id"]
        state["doc_id"] = doc_id
        detail = client.get(
            f"/api/kb/{state['kb_id']}/documents/{doc_id}",
            headers=auth(state["token"]),
        )
        assert detail.status_code == 200, detail.text
        doc = detail.json()
        assert doc["status"] == "completed", doc
        assert doc["chunk_count"] >= 1, doc
        return f"doc={doc_id} chunks={doc['chunk_count']}"

    @check("流式问答（SSE + 引用）")
    def _chat():
        conv = client.post(
            "/api/chat/conversations",
            json={"kb_ids": [state["kb_id"]]},
            headers=auth(state["token"]),
        )
        assert conv.status_code in (200, 201), conv.text
        conv_id = conv.json()["id"]
        resp = client.post(
            f"/api/chat/conversations/{conv_id}/messages",
            json={"content": "一线城市住宿费标准是多少？"},
            headers=auth(state["token"]),
        )
        assert resp.status_code == 200, resp.text
        events = parse_sse(resp.text)
        sources = next((d for n, d in events if n == "sources"), {})
        assert sources.get("citations"), sources
        answer = "".join(d.get("delta", "") for n, d in events if n == "token")
        assert answer.strip(), "回答为空"
        assert "600" in answer, answer[:120]
        assert any(n == "done" for n, _ in events)
        return f"citations={len(sources['citations'])} answer_len={len(answer)}"

    @check("数据库知识源（只读 + 脱敏）")
    def _datasource():
        from app.core.config import get_settings

        settings = get_settings()
        sqlite_path = os.path.join(settings.LOCAL_STORAGE_DIR, "datasources", "accept.db")
        conn = sqlite3.connect(sqlite_path)
        conn.execute("CREATE TABLE employees (id INTEGER PRIMARY KEY, name TEXT, email TEXT)")
        conn.executemany(
            "INSERT INTO employees VALUES (?,?,?)",
            [(1, "张三", "zhangsan@example.com"), (2, "李四", "lisi@example.com")],
        )
        conn.commit()
        conn.close()

        created = client.post(
            "/api/datasources",
            json={
                "name": "验收员工库",
                "type": "database",
                "config": {"dialect": "sqlite", "path": sqlite_path},
            },
            headers=auth(state["token"]),
        )
        assert created.status_code == 201, created.text
        ds_id = created.json()["id"]
        state["ds_id"] = ds_id

        tested = client.post(f"/api/datasources/{ds_id}/test", headers=auth(state["token"]))
        assert tested.status_code == 200, tested.text
        assert tested.json()["ok"] is True

        queried = client.post(
            f"/api/datasources/{ds_id}/query",
            json={"sql": "SELECT id, name, email FROM employees ORDER BY id"},
            headers=auth(state["token"]),
        )
        assert queried.status_code == 200, queried.text
        result = queried.json()
        assert result["rows"][0]["email"] == "z***@example.com", result
        assert "email" in result["masked_columns"]

        denied = client.post(
            f"/api/datasources/{ds_id}/query",
            json={"sql": "DELETE FROM employees"},
            headers=auth(state["token"]),
        )
        assert denied.status_code == 422, denied.text
        return "脱敏 z***@example.com，写操作 422"

    @check("Agent 工具开放与运行轨迹")
    def _agent():
        toggled = client.patch(
            f"/api/datasources/{state['ds_id']}",
            json={"agent_enabled": True},
            headers=auth(state["token"]),
        )
        assert toggled.status_code == 200, toggled.text
        tools = client.get("/api/agent/tools", headers=auth(state["token"]))
        assert tools.status_code == 200, tools.text
        assert any(d["id"] == state["ds_id"] for d in tools.json()["datasources"])

        resp = client.post(
            "/api/agent/runs",
            json={"question": "一线城市住宿费标准是多少？", "kb_ids": [state["kb_id"]]},
            headers=auth(state["token"]),
        )
        assert resp.status_code == 200, resp.text
        events = parse_sse(resp.text)
        kinds = [n for n, _ in events]
        assert kinds[0] == "step_start" and kinds[-1] == "done", kinds
        step_end = next(d for n, d in events if n == "step_end")
        assert step_end["status"] == "success", step_end
        answer = "".join(d.get("delta", "") for n, d in events if n == "token")
        assert "演示模式" in answer, answer[:200]
        run_id = events[-1][1]["run_id"]
        detail = client.get(f"/api/agent/runs/{run_id}", headers=auth(state["token"]))
        assert detail.status_code == 200, detail.text
        assert detail.json()["tool_calls"] == 1
        return f"run={run_id} tools=1"

    @check("运营分析")
    def _analytics():
        data = client.get(
            "/api/analytics/overview?days=30", headers=auth(state["token"])
        )
        assert data.status_code == 200, data.text
        payload = data.json()
        assert payload["questions"] >= 1, payload
        assert payload["agent"]["runs"] >= 1, payload
        assert payload["tokens"]["total"] > 0, payload
        heat = client.get("/api/analytics/kb-heat", headers=auth(state["token"]))
        assert heat.status_code == 200, heat.text
        assert any(item["citations"] >= 1 for item in heat.json()["items"])
        return (
            f"questions={payload['questions']} runs={payload['agent']['runs']} "
            f"tokens={payload['tokens']['total']}"
        )

    @check("审计日志")
    def _audit():
        logs = client.get("/api/audit/logs", headers=auth(state["token"]))
        assert logs.status_code == 200, logs.text
        payload = logs.json()
        actions = {item["action"] for item in payload["items"]}
        assert {"agent.run", "datasource.query"} <= actions, actions
        failed = client.get(
            "/api/audit/logs?status=failed", headers=auth(state["token"])
        )
        assert failed.status_code == 200
        assert failed.json()["total"] >= 1, failed.text
        return f"actions={sorted(actions)}"

    @check("成员权限（403）")
    def _rbac():
        inv = client.post(
            "/api/org/invitations",
            json={"email": "member.accept@example.com"},
            headers=auth(state["token"]),
        )
        assert inv.status_code in (200, 201), inv.text
        token = inv.json()["invite_token"]
        accepted = client.post(
            "/api/auth/invitations/accept",
            json={"token": token, "password": "password123"},
        )
        assert accepted.status_code == 200, accepted.text
        member = accepted.json()["access_token"]

        for path in ("/api/analytics/overview", "/api/audit/logs"):
            resp = client.get(path, headers=auth(member))
            assert resp.status_code == 403, (path, resp.status_code, resp.text)
        return "analytics/audit 均 403"

    @check("备份 / 校验 / 恢复")
    def _backup_restore():
        from scripts import backup as backup_mod

        out = os.path.join(tmp, "backup")
        manifest = backup_mod.backup(
            database_url=os.environ["DATABASE_URL"],
            storage_dir=os.environ["LOCAL_STORAGE_DIR"],
            storage_backend="local",
            output_dir=out,
        )
        assert manifest["counts"]["knowledge_bases"] >= 1, manifest["counts"]
        verified = backup_mod.verify(out)
        assert verified["database"]["sha256"] == manifest["database"]["sha256"]

        restored_db = os.path.join(tmp, "restored.db")
        backup_mod.restore(
            backup_dir=out,
            database_url=f"sqlite:///{restored_db.replace(os.sep, '/')}",
            storage_dir=os.path.join(tmp, "restored_files"),
            force=True,
        )
        conn = sqlite3.connect(restored_db)
        try:
            users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            kbs = conn.execute("SELECT COUNT(*) FROM knowledge_bases").fetchone()[0]
        finally:
            conn.close()
        assert users >= 1 and kbs >= 1, (users, kbs)
        return f"users={users} kbs={kbs}"

    client.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="全链路验收（临时环境 + 真实服务）")
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--keep", action="store_true", help="保留临时目录")
    args = parser.parse_args(argv)

    tmp = tempfile.mkdtemp(prefix="ekmp-accept-")
    server = None
    try:
        _prepare_env(tmp)
        _migrate()
        server, thread = _start_server(args.port)
        print(f"[INFO] 临时环境 {tmp}，服务 http://127.0.0.1:{args.port}")
        run_checks(f"http://127.0.0.1:{args.port}", tmp)
    except Exception as exc:  # noqa: BLE001
        print(f"[ERROR] 验收环境准备失败: {exc}")
        RESULTS.append(("环境准备", False, str(exc)))
    finally:
        if server is not None:
            server.should_exit = True
            time.sleep(0.5)
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    total = len(RESULTS)
    print(f"\n验收结果: {passed}/{total} 通过")
    if passed != total:
        for name, ok, detail in RESULTS:
            if not ok:
                print(f"  - 失败: {name} — {detail}")
        print("ACCEPTANCE_FAILED")
        return 1
    print("ACCEPTANCE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
