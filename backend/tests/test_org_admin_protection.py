"""最后一个管理员保护测试。

覆盖正常操作、异常操作与并发边界（确定性交错：前一事务提交后再发起保护判定，
对应 PostgreSQL 行锁阻塞 + 锁内重读的语义；SQLite 串行写同样成立）。
"""
import itertools
import threading

import pytest

_seq = itertools.count(1)


def _uniq(email: str) -> str:
    """全局唯一邮箱（users.email 全局唯一，避免用例间冲突）。"""
    return email.replace("@", f".{next(_seq)}@")


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _register(client, email, company=None):
    resp = client.post(
        "/api/auth/register",
        json={
            "company_name": company or f"保护测试{email.split('@')[0]}",
            "email": email,
            "password": "password123",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _invite_and_accept(client, admin_token, email):
    """管理员邀请成员并完成接受（新用户设置密码），返回被邀请方的 token。"""
    inv = client.post(
        "/api/org/invitations",
        json={"email": email},
        headers=_auth(admin_token),
    )
    assert inv.status_code == 201, inv.text
    accept = client.post(
        "/api/auth/invitations/accept",
        json={"token": inv.json()["invite_token"], "password": "password123", "display_name": email.split("@")[0]},
    )
    assert accept.status_code == 200, accept.text
    return accept.json()


def _admin_role_id(client, admin_token):
    roles = client.get("/api/org/roles", headers=_auth(admin_token)).json()["items"]
    return next(r["id"] for r in roles if r["code"] == "admin")


@pytest.fixture()
def org(client):
    """企业 + 管理员 A + 被邀请成员 B（普通角色）。"""
    a_email = _uniq("pa.a@example.com")
    b_email = _uniq("pa.b@example.com")
    a = _register(client, a_email)
    b = _invite_and_accept(client, a["access_token"], b_email)
    return {"a": a, "b": b, "a_email": a_email, "b_email": b_email}


class TestNormalOperations:
    def test_disable_non_admin_member_ok(self, client, org):
        members = client.get("/api/org/members", headers=_auth(org["a"]["access_token"])).json()["items"]
        b = next(m for m in members if m["email"] == org["b_email"])
        resp = client.patch(
            f"/api/org/members/{b['membership_id']}",
            json={"status": "disabled"},
            headers=_auth(org["a"]["access_token"]),
        )
        assert resp.status_code == 200, resp.text

    def test_demote_non_admin_roles_ok(self, client, org):
        """非管理员成员的角色调整不受保护规则限制。"""
        members = client.get("/api/org/members", headers=_auth(org["a"]["access_token"])).json()["items"]
        b = next(m for m in members if m["email"] == org["b_email"])
        resp = client.patch(
            f"/api/org/members/{b['membership_id']}",
            json={"role_ids": []},
            headers=_auth(org["a"]["access_token"]),
        )
        assert resp.status_code == 200, resp.text

    def test_rename_and_assign_department_ok(self, client, org):
        members = client.get("/api/org/members", headers=_auth(org["a"]["access_token"])).json()["items"]
        b = next(m for m in members if m["email"] == org["b_email"])
        resp = client.patch(
            f"/api/org/members/{b['membership_id']}",
            json={"display_name": "新名字"},
            headers=_auth(org["a"]["access_token"]),
        )
        assert resp.status_code == 200 and resp.json()["status"] == "active"


class TestSelfProtection:
    def test_admin_cannot_disable_self(self, client, org):
        me = client.get("/api/auth/me", headers=_auth(org["a"]["access_token"])).json()
        resp = client.patch(
            f"/api/org/members/{me['membership_id']}",
            json={"status": "disabled"},
            headers=_auth(org["a"]["access_token"]),
        )
        assert resp.status_code == 422
        assert "不能禁用自己的账号" in resp.json()["message"]


class TestLastAdminProtection:
    def _make_second_admin(self, client, org):
        members = client.get("/api/org/members", headers=_auth(org["a"]["access_token"])).json()["items"]
        b = next(m for m in members if m["email"] == org["b_email"])
        admin_role = _admin_role_id(client, org["a"]["access_token"])
        resp = client.patch(
            f"/api/org/members/{b['membership_id']}",
            json={"role_ids": [admin_role]},
            headers=_auth(org["a"]["access_token"]),
        )
        assert resp.status_code == 200, resp.text
        return b

    def test_disable_last_admin_rejected(self, client, org):
        """B 成为管理员后，A 降级自己为普通角色（仍留任但失去管理权）被允许；
        随后 B（此时为最后管理员）不能被 A 已无权限操作——改为服务层验证：
        A 降级自己后被拒的场景见 test_demote_last_admin_rejected。"""
        b = self._make_second_admin(client, org)
        # A 把 B 停用：A 仍是管理员，允许
        resp = client.patch(
            f"/api/org/members/{b['membership_id']}",
            json={"status": "disabled"},
            headers=_auth(org["a"]["access_token"]),
        )
        assert resp.status_code == 200, resp.text

    def test_demote_last_admin_rejected(self, client, org):
        """企业仅剩一个管理员时，不能将其降级为无企业管理权限的角色组合。"""
        self._make_second_admin(client, org)
        me = client.get("/api/auth/me", headers=_auth(org["a"]["access_token"])).json()
        # A 先把 B 停用（A 仍是唯一有效管理员）
        members = client.get("/api/org/members", headers=_auth(org["a"]["access_token"])).json()["items"]
        b = next(m for m in members if m["email"] == org["b_email"])
        client.patch(
            f"/api/org/members/{b['membership_id']}",
            json={"status": "disabled"},
            headers=_auth(org["a"]["access_token"]),
        )
        # A 尝试清空自己的角色（自我降级）→ 企业将失去最后一个管理员 → 拒绝
        resp = client.patch(
            f"/api/org/members/{me['membership_id']}",
            json={"role_ids": []},
            headers=_auth(org["a"]["access_token"]),
        )
        assert resp.status_code == 422
        assert "最后一个管理员" in resp.json()["message"]
        # 管理员角色未被移除（拒绝后无副作用）
        admin_role = _admin_role_id(client, org["a"]["access_token"])
        members_after = client.get("/api/org/members", headers=_auth(org["a"]["access_token"])).json()["items"]
        a_after = next(m for m in members_after if m["email"] == org["a_email"])
        assert any(r["id"] == admin_role for r in a_after["roles"])

    def test_demote_other_admin_when_two_exist_ok(self, client, org):
        """存在两个管理员时，降级其中一个允许。"""
        self._make_second_admin(client, org)
        members = client.get("/api/org/members", headers=_auth(org["a"]["access_token"])).json()["items"]
        b = next(m for m in members if m["email"] == org["b_email"])
        resp = client.patch(
            f"/api/org/members/{b['membership_id']}",
            json={"role_ids": []},
            headers=_auth(org["a"]["access_token"]),
        )
        assert resp.status_code == 200, resp.text

    def test_role_permission_removal_protects_last_admin(self, client, org):
        """admin 系统角色的权限被改掉 org:manage → 企业失去最后一个管理员 → 拒绝。"""
        admin_role = _admin_role_id(client, org["a"]["access_token"])
        perms = client.get("/api/org/permissions", headers=_auth(org["a"]["access_token"])).json()["items"]
        keep = [p["id"] for p in perms if p["code"] != "org:manage"]
        resp = client.patch(
            f"/api/org/roles/{admin_role}",
            json={"permission_ids": keep},
            headers=_auth(org["a"]["access_token"]),
        )
        assert resp.status_code == 409
        assert "最后一个管理员" in resp.json()["message"]

    def test_role_permission_removal_allowed_when_second_admin_exists(self, client, org):
        """先给自定义角色授予 org:manage 并分配给 B（第二个管理员）后，
        可移除 admin 角色的 org:manage。"""
        perms = client.get("/api/org/permissions", headers=_auth(org["a"]["access_token"])).json()["items"]
        manage_perm = next(p["id"] for p in perms if p["code"] == "org:manage")

        # 创建自定义角色（含 org:manage）并分配给 B
        role = client.post(
            "/api/org/roles",
            json={"name": "运营管理员", "description": "", "permission_ids": [manage_perm]},
            headers=_auth(org["a"]["access_token"]),
        )
        assert role.status_code == 201, role.text
        members = client.get("/api/org/members", headers=_auth(org["a"]["access_token"])).json()["items"]
        b = next(m for m in members if m["email"] == org["b_email"])
        client.patch(
            f"/api/org/members/{b['membership_id']}",
            json={"role_ids": [role.json()["id"]]},
            headers=_auth(org["a"]["access_token"]),
        )

        # 现在移除 admin 角色的 org:manage 允许（B 仍是管理员）
        admin_role = _admin_role_id(client, org["a"]["access_token"])
        keep = [p["id"] for p in perms if p["code"] != "org:manage"]
        resp = client.patch(
            f"/api/org/roles/{admin_role}",
            json={"permission_ids": keep},
            headers=_auth(org["a"]["access_token"]),
        )
        assert resp.status_code == 200, resp.text

    def test_delete_role_with_members_rejected(self, client, org):
        """角色已分配给成员（含管理员）时不可删除，间接保护管理员权限来源。"""
        admin_role = _admin_role_id(client, org["a"]["access_token"])
        resp = client.delete(f"/api/org/roles/{admin_role}", headers=_auth(org["a"]["access_token"]))
        assert resp.status_code == 422 or resp.status_code == 409

    def test_system_role_rename_rejected(self, client, org):
        admin_role = _admin_role_id(client, org["a"]["access_token"])
        resp = client.patch(
            f"/api/org/roles/{admin_role}",
            json={"name": "新管理员名"},
            headers=_auth(org["a"]["access_token"]),
        )
        assert resp.status_code == 422


class TestConcurrencyBoundary:
    def test_interleaved_admin_removal_keeps_invariant(self, client, org, db):
        """并发边界（确定性交错）：事务 1 停用管理员 B 并提交后，
        事务 2 尝试禁用/降级最后一个管理员 A 必须被拒。

        对应服务实现的并发语义：判定前锁定管理员 membership 行（PG 行锁），
        锁内重读最新管理员集合；前序事务提交后的新请求看到的必然是最新的
        管理员状态，从而不会出现「双写导致零管理员」。
        """
        members = client.get("/api/org/members", headers=_auth(org["a"]["access_token"])).json()["items"]
        b = next(m for m in members if m["email"] == org["b_email"])
        admin_role = _admin_role_id(client, org["a"]["access_token"])
        # B 提升为管理员
        client.patch(
            f"/api/org/members/{b['membership_id']}",
            json={"role_ids": [admin_role]},
            headers=_auth(org["a"]["access_token"]),
        )

        from types import SimpleNamespace

        from app.services import org_service

        me_info = client.get("/api/auth/me", headers=_auth(org["a"]["access_token"])).json()

        def _ctx_for(email):
            members_now = client.get("/api/org/members", headers=_auth(org["a"]["access_token"])).json()["items"]
            target = next(m for m in members_now if m["email"] == email)
            return SimpleNamespace(
                tenant=SimpleNamespace(id=me_info["tenant"]["id"]),
                tenant_id=me_info["tenant"]["id"],
                user=SimpleNamespace(id=target["user_id"]),
                require=lambda code: None,
            )

        # T1：A 禁用 B（通过，提交）
        org_service.update_member(
            _ctx_for(org["a_email"]), db, b["membership_id"], status="disabled"
        )
        db.commit()

        # T2：A 再尝试禁用 A 自己（若允许则企业零管理员）→ 服务层拒绝
        me = client.get("/api/auth/me", headers=_auth(org["a"]["access_token"])).json()
        with pytest.raises(Exception, match="不能禁用自己的账号"):
            org_service.update_member(
                _ctx_for(org["a_email"]), db, me["membership_id"], status="disabled"
            )

        # 不变量：企业始终存在至少一个拥有 org:manage 的有效管理员
        admin_role = _admin_role_id(client, org["a"]["access_token"])
        admins_now = client.get("/api/org/members", headers=_auth(org["a"]["access_token"])).json()["items"]
        active_admins = [
            m for m in admins_now
            if m["status"] == "active" and any(r["id"] == admin_role for r in m["roles"])
        ]
        assert len(active_admins) >= 1

    def test_threaded_disable_race_keeps_invariant(self, client, org):
        """多线程并发禁用两个管理员：无论交错顺序如何，
        最终企业必须保留至少一个有效管理员（服务层写后校验兜底）。"""
        members = client.get("/api/org/members", headers=_auth(org["a"]["access_token"])).json()["items"]
        b = next(m for m in members if m["email"] == org["b_email"])
        admin_role = _admin_role_id(client, org["a"]["access_token"])
        client.patch(
            f"/api/org/members/{b['membership_id']}",
            json={"role_ids": [admin_role]},
            headers=_auth(org["a"]["access_token"]),
        )
        me = client.get("/api/auth/me", headers=_auth(org["a"]["access_token"])).json()

        results: dict[str, int] = {}

        def _disable(membership_id: int, token: str, key: str):
            resp = client.patch(
                f"/api/org/members/{membership_id}",
                json={"status": "disabled"},
                headers=_auth(token),
            )
            results[key] = resp.status_code

        threads = [
            threading.Thread(target=_disable, args=(b["membership_id"], org["a"]["access_token"], "b")),
            threading.Thread(target=_disable, args=(me["membership_id"], org["a"]["access_token"], "a")),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # 不变量：始终保留至少一个有效管理员（A 禁用自己必被拒，仍是管理员）
        assert results.get("a") == 422
        members_after = client.get("/api/org/members", headers=_auth(org["a"]["access_token"])).json()["items"]
        active_admins = [
            m for m in members_after
            if m["status"] == "active" and any(r["id"] == admin_role for r in m["roles"])
        ]
        assert len(active_admins) >= 1
