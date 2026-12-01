"""邀请权限提升安全修复测试。

漏洞背景：POST /org/invitations 此前只校验角色属于当前租户，
任何持有 org:invite 权限的邀请人都可以通过直接构造 API 请求
提交 admin 系统角色（或任何授予 org:manage 的角色）的 role_id，
被邀请人接受后即获得企业管理员权限（权限提升）。

修复内容：
1. 创建邀请时：目标角色为管理员级别（系统 admin 角色，或授予
   org:manage 权限的任意角色）时，要求邀请人持有 org:manage 权限。
2. 接受邀请时：再次校验角色存在、属于邀请所在租户，且管理员级别
   角色的邀请人当前仍持有 org:manage 权限（防止异常/篡改数据绕过）。

测试全部通过后端 API 实际行为验证（TestClient + 独立 SQLite 库），
不依赖前端任何隐藏逻辑。
"""
import itertools
import secrets
from datetime import datetime, timedelta, timezone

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
            "company_name": company or f"邀请安全{email.split('@')[0]}",
            "email": email,
            "password": "password123",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _invite(client, token, email, role_id=None):
    return client.post(
        "/api/org/invitations",
        json={"email": email, "role_id": role_id},
        headers=_auth(token),
    )


def _accept(client, invite_token, password="password123"):
    return client.post(
        "/api/auth/invitations/accept",
        json={
            "token": invite_token,
            "password": password,
            "display_name": invite_token[:6],
        },
    )


def _role_ids(client, token):
    return client.get("/api/org/roles", headers=_auth(token)).json()["items"]


def _admin_role_id(client, token):
    return next(r["id"] for r in _role_ids(client, token) if r["code"] == "admin")


def _member_role_id(client, token):
    return next(r["id"] for r in _role_ids(client, token) if r["code"] == "member")


def _make_inviter_with_invite_perm(client, admin_token, email):
    """创建仅持有 org:invite（无 org:manage）的普通邀请人并返回其 token。"""
    inv = _invite(client, admin_token, email)
    assert inv.status_code == 201, inv.text
    accept = _accept(client, inv.json()["invite_token"])
    assert accept.status_code == 200, accept.text
    inviter_token = accept.json()["access_token"]

    # 管理员创建仅含 org:invite 权限的自定义角色并分配给该成员
    perms = client.get(
        "/api/org/permissions", headers=_auth(admin_token)
    ).json()["items"]
    invite_perm = next(p["id"] for p in perms if p["code"] == "org:invite")
    role = client.post(
        "/api/org/roles",
        json={"name": f"HR专员{next(_seq)}", "description": "", "permission_ids": [invite_perm]},
        headers=_auth(admin_token),
    )
    assert role.status_code == 201, role.text

    members = client.get("/api/org/members", headers=_auth(admin_token)).json()["items"]
    target = next(m for m in members if m["email"] == email)
    resp = client.patch(
        f"/api/org/members/{target['membership_id']}",
        json={"role_ids": [role.json()["id"]]},
        headers=_auth(admin_token),
    )
    assert resp.status_code == 200, resp.text
    return inviter_token


def _forge_invitation(db, *, tenant_id, invited_by_user_id, email, role_id):
    """直接在数据库插入邀请记录（模拟绕过 API 创建的异常/篡改数据）。"""
    from app.models.invitation import Invitation

    invitation = Invitation(
        tenant_id=tenant_id,
        email=email,
        token=secrets.token_urlsafe(32),
        status="pending",
        role_id=role_id,
        invited_by_user_id=invited_by_user_id,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    db.add(invitation)
    db.commit()
    return invitation


def _user_id_and_tenant_id(db, email):
    from app.models.membership import Membership
    from app.models.user import User

    row = (
        db.query(User.id, Membership.tenant_id)
        .join(Membership, Membership.user_id == User.id)
        .filter(User.email == email)
        .one()
    )
    return row[0], row[1]


@pytest.fixture()
def org(client):
    """企业 + 管理员 A + 仅持有 org:invite 的邀请人 B。"""
    a_email = _uniq("invs.a@example.com")
    b_email = _uniq("invs.b@example.com")
    a = _register(client, a_email)
    b_token = _make_inviter_with_invite_perm(client, a["access_token"], b_email)
    return {
        "a": a,
        "a_token": a["access_token"],
        "b_token": b_token,
        "a_email": a_email,
        "b_email": b_email,
    }


class TestCreateInvitationPermission:
    """创建邀请时的后端权限校验。"""

    def test_inviter_without_manage_cannot_invite_admin_role(self, client, org):
        """普通邀请人（仅 org:invite）直接构造请求提交 admin role_id → 403。"""
        admin_role = _admin_role_id(client, org["a_token"])
        resp = _invite(client, org["b_token"], _uniq("invs.victim@example.com"), role_id=admin_role)
        assert resp.status_code == 403, resp.text
        assert "企业管理" in resp.json()["message"]
        # 未产生邀请记录（拒绝无副作用）
        items = client.get("/api/org/invitations", headers=_auth(org["a_token"])).json()["items"]
        assert all(i["role_id"] != admin_role for i in items)

    def test_inviter_without_manage_cannot_invite_manage_granting_custom_role(
        self, client, org
    ):
        """对授予 org:manage 的自定义角色同样禁止（按权限内容判定，而非系统角色标志）。"""
        perms = client.get("/api/org/permissions", headers=_auth(org["a_token"])).json()["items"]
        invite_perm = next(p["id"] for p in perms if p["code"] == "org:invite")
        manage_perm = next(p["id"] for p in perms if p["code"] == "org:manage")
        role = client.post(
            "/api/org/roles",
            json={"name": "部门管理员", "description": "", "permission_ids": [invite_perm, manage_perm]},
            headers=_auth(org["a_token"]),
        )
        assert role.status_code == 201, role.text
        resp = _invite(client, org["b_token"], _uniq("invs.v2@example.com"), role_id=role.json()["id"])
        assert resp.status_code == 403, resp.text

    def test_inviter_without_manage_can_invite_member_role(self, client, org):
        """普通邀请人邀请普通角色不受影响。"""
        member_role = _member_role_id(client, org["a_token"])
        email = _uniq("invs.newbie@example.com")
        resp = _invite(client, org["b_token"], email, role_id=member_role)
        assert resp.status_code == 201, resp.text
        accept = _accept(client, resp.json()["invite_token"])
        assert accept.status_code == 200, accept.text
        # 被邀请人获得的是 member 角色（非 admin）
        members = client.get("/api/org/members", headers=_auth(org["a_token"])).json()["items"]
        newbie = next(m for m in members if m["email"] == email)
        assert any(r["id"] == member_role for r in newbie["roles"])
        admin_role = _admin_role_id(client, org["a_token"])
        assert all(r["id"] != admin_role for r in newbie["roles"])

    def test_inviter_without_manage_can_invite_without_role(self, client, org):
        """普通邀请人不指定角色（默认普通员工）不受影响。"""
        resp = _invite(client, org["b_token"], _uniq("invs.plain@example.com"))
        assert resp.status_code == 201, resp.text
        assert _accept(client, resp.json()["invite_token"]).status_code == 200

    def test_admin_can_invite_admin_role_and_accept(self, client, org):
        """合法流程保留：持有 org:manage 的管理员可邀请 admin 角色并生效。"""
        admin_role = _admin_role_id(client, org["a_token"])
        email = _uniq("invs.coadmin@example.com")
        resp = _invite(client, org["a_token"], email, role_id=admin_role)
        assert resp.status_code == 201, resp.text
        accept = _accept(client, resp.json()["invite_token"])
        assert accept.status_code == 200, accept.text
        members = client.get("/api/org/members", headers=_auth(org["a_token"])).json()["items"]
        coadmin = next(m for m in members if m["email"] == email)
        assert any(r["id"] == admin_role for r in coadmin["roles"])


class TestAcceptInvitationValidation:
    """接受邀请时的二次校验（防异常/篡改数据绕过创建时校验）。"""

    def test_forged_admin_invitation_rejected(self, client, org, db):
        """直接向数据库插入「普通邀请人邀请 admin 角色」的异常记录，接受时被拒。"""
        admin_role = _admin_role_id(client, org["a_token"])
        inviter_user_id, tenant_id = _user_id_and_tenant_id(db, org["b_email"])
        email = _uniq("invs.forged@example.com")
        invitation = _forge_invitation(
            db,
            tenant_id=tenant_id,
            invited_by_user_id=inviter_user_id,
            email=email,
            role_id=admin_role,
        )
        resp = _accept(client, invitation.token)
        assert resp.status_code == 422, resp.text
        assert "邀请角色无效" in resp.json()["message"]

    def test_admin_invitation_rejected_after_inviter_demoted(self, client, org):
        """管理员创建 admin 角色邀请后被降级，接受时因邀请人已无企业管理权限被拒。"""
        admin_role = _admin_role_id(client, org["a_token"])
        email = _uniq("invs.stale@example.com")
        inv = _invite(client, org["a_token"], email, role_id=admin_role)
        assert inv.status_code == 201, inv.text

        # 先把 B 提升为管理员，再降级 A 自己（此时企业仍保留管理员 B）
        members = client.get("/api/org/members", headers=_auth(org["a_token"])).json()["items"]
        b = next(m for m in members if m["email"] == org["b_email"])
        resp = client.patch(
            f"/api/org/members/{b['membership_id']}",
            json={"role_ids": [admin_role]},
            headers=_auth(org["a_token"]),
        )
        assert resp.status_code == 200, resp.text
        me = client.get("/api/auth/me", headers=_auth(org["a_token"])).json()
        resp = client.patch(
            f"/api/org/members/{me['membership_id']}",
            json={"role_ids": []},
            headers=_auth(org["a_token"]),
        )
        assert resp.status_code == 200, resp.text

        # 邀请仍处于 pending，但邀请人已失去 org:manage → 接受被拒
        resp = _accept(client, inv.json()["invite_token"])
        assert resp.status_code == 422, resp.text
        assert "邀请角色无效" in resp.json()["message"]

    def test_cross_tenant_role_in_invitation_rejected_at_accept(self, client, org, db):
        """邀请记录被篡改为其他租户的角色 → 接受被拒，不产生成员/角色绑定。"""
        other = _register(client, _uniq("invs.other@example.com"), company="其他企业X")
        other_role = _admin_role_id(client, other["access_token"])

        inviter_user_id, tenant_id = _user_id_and_tenant_id(db, org["a_email"])
        email = _uniq("invs.cross@example.com")
        invitation = _forge_invitation(
            db,
            tenant_id=tenant_id,
            invited_by_user_id=inviter_user_id,
            email=email,
            role_id=other_role,
        )
        resp = _accept(client, invitation.token)
        assert resp.status_code == 422, resp.text
        # 未加入企业、未获得角色
        members = client.get("/api/org/members", headers=_auth(org["a_token"])).json()["items"]
        assert all(m["email"] != email for m in members)

    def test_cross_tenant_role_rejected_at_create(self, client, org):
        """创建邀请时提交其他租户的 role_id → 404（租户隔离，视为不存在）。"""
        other = _register(client, _uniq("invs.other2@example.com"), company="其他企业Y")
        other_role = _admin_role_id(client, other["access_token"])
        resp = _invite(client, org["a_token"], _uniq("invs.x@example.com"), role_id=other_role)
        assert resp.status_code == 404, resp.text


class TestInvitationLifecycle:
    """已撤销 / 已过期 / 已使用的邀请不能重复接受（防重放）。"""

    def _pending_invitation(self, client, org, db, email):
        resp = _invite(client, org["a_token"], email)
        assert resp.status_code == 201, resp.text
        token = resp.json()["invite_token"]

        from app.models.invitation import Invitation

        invitation = db.query(Invitation).filter(Invitation.token == token).one()
        return invitation

    def test_revoked_invitation_cannot_accept(self, client, org, db):
        email = _uniq("invs.revoked@example.com")
        invitation = self._pending_invitation(client, org, db, email)
        invitation.status = "revoked"
        db.commit()
        resp = _accept(client, invitation.token)
        assert resp.status_code == 422, resp.text

    def test_expired_invitation_cannot_accept(self, client, org, db):
        email = _uniq("invs.expired@example.com")
        invitation = self._pending_invitation(client, org, db, email)
        invitation.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
        resp = _accept(client, invitation.token)
        assert resp.status_code == 422, resp.text

    def test_used_invitation_cannot_accept_twice(self, client, org, db):
        email = _uniq("invs.used@example.com")
        invitation = self._pending_invitation(client, org, db, email)
        first = _accept(client, invitation.token)
        assert first.status_code == 200, first.text
        second = _accept(client, invitation.token)
        assert second.status_code == 422, second.text


class TestNormalFlowUnaffected:
    def test_default_invitation_grants_member_role(self, client, org):
        """管理员不指定角色的默认邀请 → 被邀请人成为普通员工。"""
        member_role = _member_role_id(client, org["a_token"])
        email = _uniq("invs.default@example.com")
        inv = _invite(client, org["a_token"], email)
        assert inv.status_code == 201, inv.text
        accept = _accept(client, inv.json()["invite_token"])
        assert accept.status_code == 200, accept.text
        members = client.get("/api/org/members", headers=_auth(org["a_token"])).json()["items"]
        newbie = next(m for m in members if m["email"] == email)
        assert any(r["id"] == member_role for r in newbie["roles"])

    def test_admin_still_manages_org_after_fix(self, client, org):
        """修复不影响管理员正常的成员管理能力。"""
        member_role = _member_role_id(client, org["a_token"])
        email = _uniq("invs.mgmt@example.com")
        inv = _invite(client, org["a_token"], email, role_id=member_role)
        assert inv.status_code == 201
        accept = _accept(client, inv.json()["invite_token"])
        assert accept.status_code == 200
        members = client.get("/api/org/members", headers=_auth(org["a_token"])).json()["items"]
        newbie = next(m for m in members if m["email"] == email)
        resp = client.patch(
            f"/api/org/members/{newbie['membership_id']}",
            json={"status": "disabled"},
            headers=_auth(org["a_token"]),
        )
        assert resp.status_code == 200, resp.text
