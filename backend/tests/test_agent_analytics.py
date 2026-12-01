"""阶段七测试：Agent 工具调用/权限、审计日志、运营分析、租户隔离。"""
import io
import json
import os
import sqlite3

import pytest

from app.agent import Plan, ToolCall


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events = []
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


DOC = (
    "差旅报销制度\n\n"
    "第一条 住宿标准\n"
    "一线城市住宿费每晚不超过 600 元，二线城市不超过 400 元。\n\n"
    "第二条 审批流程\n"
    "返回后 15 个工作日内提交，经直属主管与财务双重审批。\n"
).encode("utf-8")


@pytest.fixture(scope="module")
def sqlite_db():
    base = os.path.abspath(os.environ.get("LOCAL_STORAGE_DIR", "./data/test_files"))
    folder = os.path.join(base, "datasources")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "agent_demo.db")
    if os.path.exists(path):
        os.remove(path)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE employees (id INTEGER PRIMARY KEY, name TEXT, email TEXT, dept TEXT)"
    )
    conn.executemany(
        "INSERT INTO employees VALUES (?,?,?,?)",
        [(1, "张三", "zhangsan@example.com", "技术部"), (2, "李四", "lisi@example.com", "财务部")],
    )
    conn.commit()
    conn.close()
    return "agent_demo.db"


@pytest.fixture(scope="module")
def ws(client, sqlite_db):
    reg = client.post(
        "/api/auth/register",
        json={"company_name": "星云科技I", "email": "admin@i.com", "password": "password123"},
    )
    assert reg.status_code == 200, reg.text
    token = reg.json()["access_token"]

    kb = client.post(
        "/api/kb", json={"name": "差旅制度库"}, headers=_auth(token)
    ).json()
    upload = client.post(
        f"/api/kb/{kb['id']}/documents",
        files={"file": ("差旅报销制度.txt", io.BytesIO(DOC), "text/plain")},
        headers=_auth(token),
    )
    assert upload.status_code == 201, upload.text

    ds = client.post(
        "/api/datasources",
        json={
            "name": "Agent 员工库",
            "type": "database",
            "config": {"dialect": "sqlite", "path": sqlite_db},
        },
        headers=_auth(token),
    )
    assert ds.status_code == 201, ds.text
    ds_id = ds.json()["id"]

    inv = client.post(
        "/api/org/invitations", json={"email": "staff@i.com"}, headers=_auth(token)
    ).json()
    emp = client.post(
        "/api/auth/invitations/accept",
        json={"token": inv["invite_token"], "password": "password123"},
    ).json()["access_token"]

    return {"token": token, "kb_id": kb["id"], "ds_id": ds_id, "emp_token": emp}


@pytest.fixture(scope="module")
def other_tenant(client):
    reg = client.post(
        "/api/auth/register",
        json={"company_name": "星云科技J", "email": "admin@j.com", "password": "password123"},
    )
    assert reg.status_code == 200, reg.text
    return reg.json()["access_token"]


class TestAgent:
    def test_tools_require_explicit_enable(self, client, ws):
        data = client.get("/api/agent/tools", headers=_auth(ws["token"])).json()
        names = [t["name"] for t in data["tools"]]
        assert names == ["kb_search", "db_query", "api_call"]
        # 默认不开放
        assert all(d["id"] != ws["ds_id"] for d in data["datasources"])

        resp = client.patch(
            f"/api/datasources/{ws['ds_id']}",
            json={"agent_enabled": True},
            headers=_auth(ws["token"]),
        )
        assert resp.status_code == 200
        assert resp.json()["agent_enabled"] is True

        data = client.get("/api/agent/tools", headers=_auth(ws["token"])).json()
        assert any(d["id"] == ws["ds_id"] for d in data["datasources"])

    def test_demo_run_uses_kb_tool(self, client, ws):
        conv = client.get("/api/agent/runs", headers=_auth(ws["token"])).json()
        assert conv == {"items": []}

        resp = client.post(
            "/api/agent/runs",
            json={"question": "一线城市住宿费标准是多少？", "kb_ids": [ws["kb_id"]]},
            headers=_auth(ws["token"]),
        )
        assert resp.status_code == 200, resp.text
        events = parse_sse(resp.text)
        names = [e[0] for e in events]
        assert names[0] == "step_start"
        assert "step_end" in names and names[-1] == "done"

        step_start = events[0][1]
        assert step_start["name"] == "kb_search"
        step_end = next(d for n, d in events if n == "step_end")
        assert step_end["status"] == "success"

        answer = "".join(d.get("delta", "") for n, d in events if n == "token")
        assert "600" in answer
        assert "演示模式" in answer

        done = events[-1][1]
        assert done["status"] == "completed"
        assert done["tool_calls"] == 1

        runs = client.get("/api/agent/runs", headers=_auth(ws["token"])).json()["items"]
        run = next(r for r in runs if r["id"] == done["run_id"])
        assert run["tool_calls"] == 1

        detail = client.get(
            f"/api/agent/runs/{done['run_id']}", headers=_auth(ws["token"])
        ).json()
        assert detail["steps"][0]["name"] == "kb_search"
        assert detail["steps"][0]["status"] == "success"
        assert detail["prompt_tokens"] > 0

    def test_scripted_planner_executes_db_tool(self, client, ws):
        """通过注入规划器验证真实工具循环（无需外部模型）。"""
        from app.api.deps import load_context
        from app.db.session import SessionLocal
        from app.services import agent_service

        db = SessionLocal()
        try:
            ctx = load_context(db, ws["token"])
            run = agent_service.create_run(
                ctx, db, question="查一下员工列表", kb_ids=[ws["kb_id"]]
            )
            db.commit()

            def planner(messages, tools):
                tool_msgs = [m for m in messages if m.get("role") == "tool"]
                if not tool_msgs:
                    return Plan(
                        tool_calls=[
                            ToolCall(
                                id="c1",
                                name="db_query",
                                arguments={
                                    "datasource_id": ws["ds_id"],
                                    "sql": "SELECT id, name, email FROM employees ORDER BY id",
                                    "limit": 5,
                                },
                            )
                        ]
                    )
                payload = json.loads(tool_msgs[0]["content"])
                assert payload["tool"] == "db_query"
                assert payload["row_count"] == 2
                assert payload["rows"][0]["email"] == "z***@example.com"
                return Plan(content="共查询到 2 名员工，邮箱已脱敏。")

            events = list(agent_service.iterate_run(db, ctx, run.id, planner=planner))
            kinds = [e[0] for e in events]
            assert kinds[0] == "step_start"
            assert kinds[-1] == "done"

            step_end = next(d for n, d in events if n == "step_end")
            assert step_end["status"] == "success"
            assert step_end["result"]["row_count"] == 2

            detail = agent_service.get_run(ctx, db, run.id)
            assert detail["status"] == "completed"
            assert detail["tool_calls"] == 1
            assert "2 名员工" in detail["answer"]
            assert detail["steps"][0]["status"] == "success"
        finally:
            db.close()

    def test_write_sql_tool_step_fails(self, client, ws):
        from app.api.deps import load_context
        from app.db.session import SessionLocal
        from app.services import agent_service

        db = SessionLocal()
        try:
            ctx = load_context(db, ws["token"])
            run = agent_service.create_run(ctx, db, question="删掉员工", kb_ids=[])
            db.commit()

            def planner(messages, tools):
                if not any(m.get("role") == "tool" for m in messages):
                    return Plan(
                        tool_calls=[
                            ToolCall(
                                id="c1",
                                name="db_query",
                                arguments={
                                    "datasource_id": ws["ds_id"],
                                    "sql": "DELETE FROM employees",
                                },
                            )
                        ]
                    )
                return Plan(content="该操作被安全策略拒绝。")

            events = list(agent_service.iterate_run(db, ctx, run.id, planner=planner))
            step_end = next(d for n, d in events if n == "step_end")
            assert step_end["status"] == "failed"
            assert "禁止" in step_end["error"] or "SELECT" in step_end["error"]

            detail = agent_service.get_run(ctx, db, run.id)
            assert detail["status"] == "completed"  # 工具失败不中断整体运行
            assert detail["steps"][0]["status"] == "failed"
        finally:
            db.close()

    def test_member_db_tool_denied(self, client, ws):
        from app.api.deps import load_context
        from app.db.session import SessionLocal
        from app.services import agent_service

        db = SessionLocal()
        try:
            ctx = load_context(db, ws["emp_token"])
            # 员工无 datasource:use，工具执行应失败且给出权限提示
            with pytest.raises(Exception) as exc:
                agent_service.execute_tool(
                    ctx, db, "db_query", {"datasource_id": ws["ds_id"], "sql": "SELECT 1"}
                )
            assert "权限" in str(exc.value)
        finally:
            db.close()

    def test_cross_tenant_run_hidden(self, client, ws, other_tenant):
        resp = client.post(
            "/api/agent/runs",
            json={"question": "住宿标准", "kb_ids": [ws["kb_id"]]},
            headers=_auth(ws["token"]),
        )
        run_id = parse_sse(resp.text)[-1][1]["run_id"]

        assert (
            client.get(
                f"/api/agent/runs/{run_id}", headers=_auth(other_tenant)
            ).status_code
            == 404
        )
        assert (
            client.get("/api/agent/runs", headers=_auth(other_tenant)).json()["items"]
            == []
        )


class TestAnalytics:
    @pytest.fixture(scope="class", autouse=True)
    def prepare_chat(self, client, ws):
        """产生一条问答 + 点赞，供统计使用。"""
        conv = client.post(
            "/api/chat/conversations", json={"kb_ids": [ws["kb_id"]]}, headers=_auth(ws["token"])
        ).json()
        client.post(
            f"/api/chat/conversations/{conv['id']}/messages",
            json={"content": "住宿费标准"},
            headers=_auth(ws["token"]),
        )
        detail = client.get(
            f"/api/chat/conversations/{conv['id']}", headers=_auth(ws["token"])
        ).json()
        assistant_id = detail["messages"][1]["id"]
        client.post(
            f"/api/chat/messages/{assistant_id}/feedback",
            json={"rating": "like", "comment": ""},
            headers=_auth(ws["token"]),
        )

    def test_overview(self, client, ws):
        data = client.get("/api/analytics/overview?days=30", headers=_auth(ws["token"])).json()
        assert data["questions"] >= 1
        assert data["conversations"] >= 1
        assert data["active_users"] >= 1
        assert data["satisfaction"]["like"] >= 1
        assert data["satisfaction"]["rate"] == 100.0
        assert data["tokens"]["total"] > 0
        assert data["avg_latency_ms"] >= 0

    def test_trend_and_tokens(self, client, ws):
        trend = client.get("/api/analytics/qa-trend?days=7", headers=_auth(ws["token"])).json()["items"]
        assert len(trend) == 7
        assert sum(item["questions"] for item in trend) >= 1
        assert any(item["agent_runs"] >= 1 for item in trend)

        tokens = client.get("/api/analytics/tokens?days=7", headers=_auth(ws["token"])).json()["items"]
        assert len(tokens) == 7
        assert sum(item["prompt"] for item in tokens) > 0

    def test_kb_heat(self, client, ws):
        items = client.get("/api/analytics/kb-heat", headers=_auth(ws["token"])).json()["items"]
        row = next(i for i in items if i["kb_id"] == ws["kb_id"])
        assert row["documents"] == 1
        assert row["chunks"] >= 1
        assert row["citations"] >= 1

    def test_member_forbidden(self, client, ws):
        assert (
            client.get("/api/analytics/overview", headers=_auth(ws["emp_token"])).status_code
            == 403
        )

    def test_cross_tenant_zero(self, client, other_tenant):
        data = client.get("/api/analytics/overview", headers=_auth(other_tenant)).json()
        assert data["questions"] == 0
        assert data["tokens"]["total"] == 0


class TestAudit:
    def test_datasource_query_audited(self, client, ws):
        client.post(
            f"/api/datasources/{ws['ds_id']}/query",
            json={"sql": "SELECT id FROM employees LIMIT 1"},
            headers=_auth(ws["token"]),
        )
        logs = client.get(
            "/api/audit/logs?action=datasource.query", headers=_auth(ws["token"])
        ).json()
        assert logs["total"] >= 1
        assert logs["items"][0]["action"] == "datasource.query"
        assert "password" not in json.dumps(logs, ensure_ascii=False)

    def test_failed_action_audited(self, client, ws):
        client.post(
            f"/api/datasources/{ws['ds_id']}/query",
            json={"sql": "DELETE FROM employees"},
            headers=_auth(ws["token"]),
        )
        logs = client.get(
            "/api/audit/logs?action=datasource.query&status=failed",
            headers=_auth(ws["token"]),
        ).json()
        assert logs["total"] >= 1
        assert "DELETE" in logs["items"][0]["detail"]

    def test_agent_run_audited(self, client, ws):
        logs = client.get("/api/audit/logs?action=agent.run", headers=_auth(ws["token"])).json()
        assert logs["total"] >= 1
        assert logs["items"][0]["resource_type"] == "agent_run"

    def test_kb_delete_audited(self, client, ws):
        kb = client.post("/api/kb", json={"name": "临时库"}, headers=_auth(ws["token"])).json()
        client.delete(f"/api/kb/{kb['id']}", headers=_auth(ws["token"]))
        logs = client.get("/api/audit/logs?action=kb.delete", headers=_auth(ws["token"])).json()
        assert logs["total"] >= 1
        assert logs["items"][0]["resource_id"] == str(kb["id"])

    def test_member_cannot_read_logs(self, client, ws):
        assert (
            client.get("/api/audit/logs", headers=_auth(ws["emp_token"])).status_code == 403
        )

    def test_cross_tenant_logs_isolated(self, client, other_tenant):
        logs = client.get("/api/audit/logs", headers=_auth(other_tenant)).json()
        assert logs["total"] == 0
