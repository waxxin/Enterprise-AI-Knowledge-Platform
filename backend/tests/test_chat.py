"""阶段五测试：SSE 流式问答、引用、会话隔离、知识库授权、反馈。"""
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


DOC = (
    "差旅报销制度\n\n"
    "第一条 报销标准\n"
    "员工出差住宿费按城市级别执行：一线城市每晚不超过 600 元，二线城市不超过 400 元。\n"
    "交通费凭票据实报销，市内交通每日不超过 100 元。\n\n"
    "第二条 审批流程\n"
    "差旅报销需在返回后 15 个工作日内提交，经直属主管与财务双重审批。\n"
).encode("utf-8")


@pytest.fixture(scope="module")
def ws(client):
    """企业 E：管理员 + 知识库（含已处理文档）+ 员工（无知识库授权）。"""
    reg = client.post(
        "/api/auth/register",
        json={"company_name": "星云科技E", "email": "admin@e.com", "password": "password123"},
    )
    assert reg.status_code == 200, reg.text
    token = reg.json()["access_token"]

    kb = client.post(
        "/api/kb", json={"name": "财务制度库", "category": "制度"}, headers=_auth(token)
    ).json()
    empty_kb = client.post(
        "/api/kb", json={"name": "空知识库"}, headers=_auth(token)
    ).json()

    upload = client.post(
        f"/api/kb/{kb['id']}/documents",
        files={"file": ("差旅报销制度.txt", io.BytesIO(DOC), "text/plain")},
        headers=_auth(token),
    )
    assert upload.status_code == 201, upload.text
    assert upload.json()["status"] == "completed"

    inv = client.post(
        "/api/org/invitations", json={"email": "staff@e.com"}, headers=_auth(token)
    ).json()
    emp = client.post(
        "/api/auth/invitations/accept",
        json={"token": inv["invite_token"], "password": "password123"},
    ).json()["access_token"]

    return {
        "token": token,
        "kb_id": kb["id"],
        "empty_kb_id": empty_kb["id"],
        "emp_token": emp,
    }


@pytest.fixture(scope="module")
def outsider(client):
    reg = client.post(
        "/api/auth/register",
        json={"company_name": "星云科技F", "email": "admin@f.com", "password": "password123"},
    )
    assert reg.status_code == 200, reg.text
    return {"token": reg.json()["access_token"]}


def _create_conversation(client, token, kb_ids):
    resp = client.post(
        "/api/chat/conversations", json={"kb_ids": kb_ids}, headers=_auth(token)
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


class TestChatFlow:
    def test_stream_answer_with_citations(self, client, ws):
        conv_id = _create_conversation(client, ws["token"], [ws["kb_id"]])
        resp = client.post(
            f"/api/chat/conversations/{conv_id}/messages",
            json={"content": "一线城市住宿费标准是多少？"},
            headers=_auth(ws["token"]),
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")

        events = parse_sse(resp.text)
        names = [e[0] for e in events]
        assert names[0] == "sources"
        assert "token" in names
        assert names[-1] == "done"

        sources = events[0][1]
        assert sources["demo_mode"] is True  # 测试环境为 demo 供应商
        assert sources["citations"], "应返回引用来源"
        top = sources["citations"][0]
        assert top["title"] == "差旅报销制度"
        assert top["kb_name"] == "财务制度库"
        assert "600" in top["snippet"]

        answer = "".join(d["delta"] for name, d in events if name == "token")
        assert "600" in answer
        assert "演示模式" in answer  # 显式标注，避免误认为真实模型

        done = events[-1][1]
        assert done["status"] == "completed"

        # 消息落库：用户 + 助手，助手保存引用与状态
        detail = client.get(
            f"/api/chat/conversations/{conv_id}", headers=_auth(ws["token"])
        ).json()
        assert len(detail["messages"]) == 2
        assistant = detail["messages"][1]
        assert assistant["role"] == "assistant"
        assert assistant["status"] == "completed"
        assert assistant["citations"]
        assert assistant["content"] == answer

    def test_empty_knowledge_base_returns_no_context(self, client, ws):
        conv_id = _create_conversation(client, ws["token"], [ws["empty_kb_id"]])
        resp = client.post(
            f"/api/chat/conversations/{conv_id}/messages",
            json={"content": "年假有几天？"},
            headers=_auth(ws["token"]),
        )
        events = parse_sse(resp.text)
        assert events[0][1]["citations"] == []
        answer = "".join(d["delta"] for name, d in events if name == "token")
        assert "未在企业知识库中找到" in answer

    def test_feedback(self, client, ws):
        conv_id = _create_conversation(client, ws["token"], [ws["kb_id"]])
        client.post(
            f"/api/chat/conversations/{conv_id}/messages",
            json={"content": "审批流程是什么？"},
            headers=_auth(ws["token"]),
        )
        detail = client.get(
            f"/api/chat/conversations/{conv_id}", headers=_auth(ws["token"])
        ).json()
        assistant_id = detail["messages"][1]["id"]

        resp = client.post(
            f"/api/chat/messages/{assistant_id}/feedback",
            json={"rating": "dislike", "comment": "引用不准确"},
            headers=_auth(ws["token"]),
        )
        assert resp.status_code == 200
        detail = client.get(
            f"/api/chat/conversations/{conv_id}", headers=_auth(ws["token"])
        ).json()
        assert detail["messages"][1]["rating"] == "dislike"

    def test_conversation_list_and_rename(self, client, ws):
        conv_id = _create_conversation(client, ws["token"], [ws["kb_id"]])
        client.post(
            f"/api/chat/conversations/{conv_id}/messages",
            json={"content": "住宿费标准"},
            headers=_auth(ws["token"]),
        )
        items = client.get("/api/chat/conversations", headers=_auth(ws["token"])).json()["items"]
        target = next(i for i in items if i["id"] == conv_id)
        assert target["title"] != "新对话"  # 首问自动命名

        resp = client.patch(
            f"/api/chat/conversations/{conv_id}",
            json={"title": "报销问题"},
            headers=_auth(ws["token"]),
        )
        assert resp.status_code == 200
        assert resp.json()["title"] == "报销问题"

    def test_delete_conversation(self, client, ws):
        conv_id = _create_conversation(client, ws["token"], [ws["kb_id"]])
        assert (
            client.delete(f"/api/chat/conversations/{conv_id}", headers=_auth(ws["token"])).status_code
            == 200
        )
        assert (
            client.get(f"/api/chat/conversations/{conv_id}", headers=_auth(ws["token"])).status_code
            == 404
        )


class TestStopGeneration:
    def test_generator_close_marks_stopped(self):
        """客户端中断（生成器关闭）时保存已生成内容并标记 stopped。"""
        from app.services import chat_service

        captured: dict = {}

        def on_done(content: str, status: str, error: Exception | None) -> None:
            captured.update(content=content, status=status, error=error)

        stream = chat_service.stream_answer(
            [{"role": "user", "content": "住宿标准"}], on_done=on_done
        )
        first = next(stream)
        assert first
        stream.close()  # 模拟前端点击「停止生成」

        assert captured["status"] == "stopped"
        assert captured["error"] is None
        assert captured["content"]


class TestChatIsolation:
    def test_cross_tenant_conversation_404(self, client, ws, outsider):
        conv_id = _create_conversation(client, ws["token"], [ws["kb_id"]])
        assert (
            client.get(
                f"/api/chat/conversations/{conv_id}", headers=_auth(outsider["token"])
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/chat/conversations/{conv_id}/messages",
                json={"content": "越权提问"},
                headers=_auth(outsider["token"]),
            ).status_code
            == 404
        )

    def test_employee_without_kb_grant_denied(self, client, ws):
        # 员工有 chat:use / kb:read，但未被授权该知识库 → 创建会话即 403
        resp = client.post(
            "/api/chat/conversations",
            json={"kb_ids": [ws["kb_id"]]},
            headers=_auth(ws["emp_token"]),
        )
        assert resp.status_code == 403

        # 管理员授权为 viewer 后可创建并问答
        members = client.get(
            "/api/org/members", headers=_auth(ws["token"])
        ).json()["items"]
        emp = next(m for m in members if m["email"] == "staff@e.com")
        grant = client.post(
            f"/api/kb/{ws['kb_id']}/members",
            json={"user_id": emp["user_id"], "role": "viewer"},
            headers=_auth(ws["token"]),
        )
        assert grant.status_code == 201, grant.text

        conv_id = _create_conversation(client, ws["emp_token"], [ws["kb_id"]])
        resp = client.post(
            f"/api/chat/conversations/{conv_id}/messages",
            json={"content": "住宿标准"},
            headers=_auth(ws["emp_token"]),
        )
        assert resp.status_code == 200
        events = parse_sse(resp.text)
        assert events[0][1]["citations"]

    def test_conversation_hidden_from_same_tenant_other_user(self, client, ws):
        conv_id = _create_conversation(client, ws["token"], [ws["kb_id"]])
        # 员工已获授权知识库，但会话属于管理员个人
        assert (
            client.get(
                f"/api/chat/conversations/{conv_id}", headers=_auth(ws["emp_token"])
            ).status_code
            == 404
        )

    def test_unauthorized_kb_in_new_conversation(self, client, outsider, ws):
        # F 企业访问 E 企业的知识库
        resp = client.post(
            "/api/chat/conversations",
            json={"kb_ids": [ws["kb_id"]]},
            headers=_auth(outsider["token"]),
        )
        assert resp.status_code == 404
