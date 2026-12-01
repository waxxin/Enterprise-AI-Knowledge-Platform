"""阶段六测试：数据库只读查询、SQL 白名单、行数上限、脱敏、SSRF 防护、隔离。"""
import json
import os
import sqlite3

import httpx
import pytest


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def sqlite_db():
    """在知识源目录创建演示 SQLite 数据库（150 行员工数据）。"""
    base = os.path.abspath(os.environ.get("LOCAL_STORAGE_DIR", "./data/test_files"))
    folder = os.path.join(base, "datasources")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "emp_demo.db")
    if os.path.exists(path):
        os.remove(path)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE employees (id INTEGER PRIMARY KEY, name TEXT, email TEXT, "
        "phone TEXT, salary INTEGER, dept TEXT)"
    )
    rows = [
        (i, f"员工{i}", f"user{i}@example.com", f"1380000{i:04d}", 10000 + i, "技术部")
        for i in range(1, 151)
    ]
    conn.executemany("INSERT INTO employees VALUES (?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()
    return "emp_demo.db"


@pytest.fixture(scope="module")
def ws(client):
    reg = client.post(
        "/api/auth/register",
        json={"company_name": "星云科技G", "email": "admin@g.com", "password": "password123"},
    )
    assert reg.status_code == 200, reg.text
    return {"token": reg.json()["access_token"]}


@pytest.fixture(scope="module")
def db_source(client, ws, sqlite_db):
    resp = client.post(
        "/api/datasources",
        json={
            "name": "员工演示库",
            "type": "database",
            "description": "本地 SQLite 演示数据",
            "config": {"dialect": "sqlite", "path": sqlite_db},
            "secrets": {},
        },
        headers=_auth(ws["token"]),
    )
    assert resp.status_code == 201, resp.text
    return {"id": resp.json()["id"], "token": ws["token"]}


class TestDatabaseSource:
    def test_create_masks_sensitive_fields(self, client, db_source):
        detail = client.get(
            f"/api/datasources/{db_source['id']}", headers=_auth(db_source["token"])
        ).json()
        assert detail["type"] == "database"
        assert detail["credential_set"]["password"] is False
        assert "path" not in detail["config"]  # 本地路径不返回

    def test_missing_sqlite_file_rejected(self, client, ws):
        resp = client.post(
            "/api/datasources",
            json={
                "name": "不存在的库",
                "type": "database",
                "config": {"dialect": "sqlite", "path": "nope.db"},
            },
            headers=_auth(ws["token"]),
        )
        assert resp.status_code == 422

    def test_path_traversal_rejected(self, client, ws):
        resp = client.post(
            "/api/datasources",
            json={
                "name": "越权路径",
                "type": "database",
                "config": {"dialect": "sqlite", "path": "../../../etc/passwd"},
            },
            headers=_auth(ws["token"]),
        )
        assert resp.status_code == 422

    def test_connection_test(self, client, db_source):
        resp = client.post(
            f"/api/datasources/{db_source['id']}/test", headers=_auth(db_source["token"])
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["ok"] is True

    def test_select_with_masking(self, client, db_source):
        resp = client.post(
            f"/api/datasources/{db_source['id']}/query",
            json={"sql": "SELECT id, name, email, phone, salary FROM employees ORDER BY id LIMIT 3"},
            headers=_auth(db_source["token"]),
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["row_count"] == 3
        assert "email" in data["masked_columns"] and "phone" in data["masked_columns"]
        row = data["rows"][0]
        assert row["email"] == "u***@example.com"
        assert row["phone"].startswith("138")
        assert "****" in row["phone"]
        assert row["salary"] == "***"

    def test_row_limit_and_truncation(self, client, db_source):
        resp = client.post(
            f"/api/datasources/{db_source['id']}/query",
            json={"sql": "SELECT * FROM employees"},
            headers=_auth(db_source["token"]),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["row_count"] == 100
        assert data["truncated"] is True

    def test_write_sql_rejected(self, client, db_source):
        for sql in [
            "DELETE FROM employees",
            "UPDATE employees SET salary = 0",
            "INSERT INTO employees (id) VALUES (999)",
            "DROP TABLE employees",
            "SELECT 1; DELETE FROM employees",
            "WITH x AS (SELECT 1) DELETE FROM employees",
            "SELECT * INTO new_table FROM employees",
        ]:
            resp = client.post(
                f"/api/datasources/{db_source['id']}/query",
                json={"sql": sql},
                headers=_auth(db_source["token"]),
            )
            assert resp.status_code == 422, f"{sql} 应被拒绝，实际 {resp.status_code}"

    def test_runs_recorded(self, client, db_source):
        runs = client.get(
            f"/api/datasources/{db_source['id']}/runs", headers=_auth(db_source["token"])
        ).json()["items"]
        assert runs, "应记录执行历史"
        assert any(r["kind"] == "query" for r in runs)
        assert any(r["kind"] == "test" for r in runs)
        assert all("password" not in json.dumps(r) for r in runs)


class TestApiSource:
    def test_ssrf_blocks_private_and_internal(self, client, ws):
        for url in [
            "http://127.0.0.1:8000",
            "http://localhost:8080",
            "http://169.254.169.254/latest/meta-data",
            "http://10.0.0.5/api",
            "http://192.168.1.1/api",
            "file:///etc/passwd",
            "ftp://example.com/a",
        ]:
            resp = client.post(
                "/api/datasources",
                json={
                    "name": f"恶意源{url[:10]}",
                    "type": "api",
                    "config": {"base_url": url},
                },
                headers=_auth(ws["token"]),
            )
            assert resp.status_code == 422, f"{url} 应被阻止"

    def test_api_call_with_auth_and_retry(self, client, ws, monkeypatch):
        from app.core import netguard
        from app.services import datasource_service

        # 模拟公网 DNS 解析，避免依赖真实网络
        monkeypatch.setattr(netguard, "resolve_ips", lambda host: ["93.184.216.34"])

        created = client.post(
            "/api/datasources",
            json={
                "name": "公开天气接口",
                "type": "api",
                "config": {
                    "base_url": "https://api.example.com",
                    "method": "GET",
                    "retries": 1,
                },
                "secrets": {"auth_type": "bearer", "token": "secret-token-value"},
            },
            headers=_auth(ws["token"]),
        )
        assert created.status_code == 201, created.text
        ds = created.json()
        assert ds["credential_set"]["token_masked"].startswith("***")
        assert "secret-token-value" not in json.dumps(ds)

        calls: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append({"url": str(request.url), "auth": request.headers.get("authorization")})
            if len(calls) == 1:
                return httpx.Response(503, json={"error": "temporarily unavailable"})
            return httpx.Response(200, json={"city": "北京", "temp": 18})

        monkeypatch.setattr(
            datasource_service,
            "build_http_client",
            lambda timeout: httpx.Client(transport=httpx.MockTransport(handler), timeout=timeout),
        )

        resp = client.post(
            f"/api/datasources/{ds['id']}/call",
            json={"path": "/v1/weather", "params": {"city": "beijing"}},
            headers=_auth(ws["token"]),
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["status_code"] == 200
        assert data["data"]["city"] == "北京"
        assert len(calls) == 2, "首次 503 应触发一次重试"
        assert calls[0]["auth"] == "Bearer secret-token-value"
        assert "city=beijing" in calls[0]["url"]

    def test_redirect_to_private_blocked(self, client, ws, monkeypatch):
        from app.core import netguard
        from app.services import datasource_service

        monkeypatch.setattr(netguard, "resolve_ips", lambda host: ["93.184.216.34"])
        created = client.post(
            "/api/datasources",
            json={
                "name": "重定向攻击源",
                "type": "api",
                "config": {"base_url": "https://api.example.com"},
            },
            headers=_auth(ws["token"]),
        )
        ds_id = created.json()["id"]

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})

        monkeypatch.setattr(
            datasource_service,
            "build_http_client",
            lambda timeout: httpx.Client(transport=httpx.MockTransport(handler), timeout=timeout),
        )

        resp = client.post(
            f"/api/datasources/{ds_id}/call", json={"path": "/x"}, headers=_auth(ws["token"])
        )
        assert resp.status_code == 422
        assert "私有" in resp.json()["message"] or "内网" in resp.json()["message"]

    def test_absolute_path_rejected(self, client, ws, monkeypatch):
        from app.core import netguard

        monkeypatch.setattr(netguard, "resolve_ips", lambda host: ["93.184.216.34"])
        created = client.post(
            "/api/datasources",
            json={
                "name": "路径注入测试",
                "type": "api",
                "config": {"base_url": "https://api.example.com"},
            },
            headers=_auth(ws["token"]),
        )
        ds_id = created.json()["id"]
        resp = client.post(
            f"/api/datasources/{ds_id}/call",
            json={"path": "http://evil.com/x"},
            headers=_auth(ws["token"]),
        )
        assert resp.status_code == 422


class TestIsolation:
    def test_cross_tenant_invisible(self, client, db_source):
        reg = client.post(
            "/api/auth/register",
            json={"company_name": "星云科技H", "email": "admin@h.com", "password": "password123"},
        )
        other = reg.json()["access_token"]

        items = client.get("/api/datasources", headers=_auth(other)).json()["items"]
        assert items == []

        assert (
            client.get(
                f"/api/datasources/{db_source['id']}", headers=_auth(other)
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/datasources/{db_source['id']}/query",
                json={"sql": "SELECT 1"},
                headers=_auth(other),
            ).status_code
            == 404
        )

    def test_employee_denied(self, client, ws):
        inv = client.post(
            "/api/org/invitations", json={"email": "staff@g.com"}, headers=_auth(ws["token"])
        ).json()
        emp = client.post(
            "/api/auth/invitations/accept",
            json={"token": inv["invite_token"], "password": "password123"},
        ).json()["access_token"]

        # 普通员工无 datasource:use / manage
        assert client.get("/api/datasources", headers=_auth(emp)).status_code == 403
        assert (
            client.post(
                "/api/datasources",
                json={"name": "私建", "type": "api", "config": {"base_url": "https://api.example.com"}},
                headers=_auth(emp),
            ).status_code
            == 403
        )
