"""阶段三核心测试：认证流程、租户隔离、权限校验、双模式行为。"""
import pytest


def _auth(client, token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def tenant_a(client):
    """企业 A：管理员 token。"""
    resp = client.post(
        "/api/auth/register",
        json={"company_name": "星云科技A", "email": "admin@a.com", "password": "password123"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.fixture(scope="module")
def tenant_b(client):
    """企业 B：管理员 token。"""
    resp = client.post(
        "/api/auth/register",
        json={"company_name": "星云科技B", "email": "admin@b.com", "password": "password123"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# 注册与登录
# ---------------------------------------------------------------------------

class TestAuth:
    def test_register_creates_admin(self, client, tenant_a):
        assert "access_token" in tenant_a
        me = client.get("/api/auth/me", headers=_auth(client, tenant_a["access_token"])).json()
        assert me["tenant"]["name"] == "星云科技A"
        assert "org:manage" in me["permissions"]

    def test_duplicate_email_rejected(self, client, tenant_a):
        resp = client.post(
            "/api/auth/register",
            json={"company_name": "另一家企业", "email": "admin@a.com", "password": "password123"},
        )
        assert resp.status_code == 409

    def test_duplicate_tenant_name_rejected(self, client, tenant_a):
        resp = client.post(
            "/api/auth/register",
            json={"company_name": "星云科技A", "email": "x@x.com", "password": "password123"},
        )
        assert resp.status_code == 409

    def test_login_success_and_failure(self, client):
        ok = client.post(
            "/api/auth/login", json={"email": "admin@a.com", "password": "password123"}
        )
        assert ok.status_code == 200
        bad = client.post(
            "/api/auth/login", json={"email": "admin@a.com", "password": "wrong-pass"}
        )
        assert bad.status_code == 401

    def test_me_requires_auth(self, client):
        assert client.get("/api/auth/me").status_code == 401


# ---------------------------------------------------------------------------
# 租户隔离（核心安全测试）
# ---------------------------------------------------------------------------

class TestTenantIsolation:
    def test_department_not_visible_across_tenants(self, client, tenant_a, tenant_b):
        # A 创建部门
        resp = client.post(
            "/api/org/departments",
            json={"name": "人力资源部"},
            headers=_auth(client, tenant_a["access_token"]),
        )
        assert resp.status_code == 201
        dept_a_id = resp.json()["id"]

        # B 的管理员列表中不应出现 A 的部门
        b_depts = client.get(
            "/api/org/departments", headers=_auth(client, tenant_b["access_token"])
        ).json()["items"]
        assert all(d["id"] != dept_a_id for d in b_depts)

        # B 无法按 id 访问 A 的部门（表现为不存在）
        resp = client.patch(
            f"/api/org/departments/{dept_a_id}",
            json={"name": "篡改"},
            headers=_auth(client, tenant_b["access_token"]),
        )
        assert resp.status_code == 404

        resp = client.delete(
            f"/api/org/departments/{dept_a_id}",
            headers=_auth(client, tenant_b["access_token"]),
        )
        assert resp.status_code == 404

        # A 仍可正常访问
        resp = client.patch(
            f"/api/org/departments/{dept_a_id}",
            json={"name": "人力资源部-改"},
            headers=_auth(client, tenant_a["access_token"]),
        )
        assert resp.status_code == 200

    def test_member_update_isolated(self, client, tenant_a, tenant_b):
        b_members = client.get(
            "/api/org/members", headers=_auth(client, tenant_b["access_token"])
        ).json()["items"]
        b_membership_id = b_members[0]["membership_id"]

        # A 不能改 B 的成员
        resp = client.patch(
            f"/api/org/members/{b_membership_id}",
            json={"status": "disabled"},
            headers=_auth(client, tenant_a["access_token"]),
        )
        assert resp.status_code == 404

    def test_role_isolated(self, client, tenant_a, tenant_b):
        b_roles = client.get(
            "/api/org/roles", headers=_auth(client, tenant_b["access_token"])
        ).json()["items"]
        b_admin_role = next(r for r in b_roles if r["code"] == "admin")

        # A 不能改 B 的角色
        resp = client.patch(
            f"/api/org/roles/{b_admin_role['id']}",
            json={"name": "被篡改"},
            headers=_auth(client, tenant_a["access_token"]),
        )
        assert resp.status_code == 404

    def test_invitation_isolated(self, client, tenant_a, tenant_b):
        resp = client.post(
            "/api/org/invitations",
            json={"email": "newbie@b.com"},
            headers=_auth(client, tenant_b["access_token"]),
        )
        assert resp.status_code == 201
        a_list = client.get(
            "/api/org/invitations", headers=_auth(client, tenant_a["access_token"])
        ).json()["items"]
        assert all(i["email"] != "newbie@b.com" for i in a_list)


# ---------------------------------------------------------------------------
# 权限校验
# ---------------------------------------------------------------------------

class TestPermissions:
    def test_employee_cannot_manage_org(self, client, tenant_a):
        # 邀请一个员工（默认 member 角色）
        inv = client.post(
            "/api/org/invitations",
            json={"email": "employee@a.com"},
            headers=_auth(client, tenant_a["access_token"]),
        ).json()
        resp = client.post(
            "/api/auth/invitations/accept",
            json={"token": inv["invite_token"], "password": "password123", "display_name": "员工甲"},
        )
        assert resp.status_code == 200
        emp_token = resp.json()["access_token"]

        # 员工可以读，但不能管理
        assert (
            client.get("/api/org/departments", headers=_auth(client, emp_token)).status_code
            == 200
        )
        assert (
            client.post(
                "/api/org/departments", json={"name": "私建部门"}, headers=_auth(client, emp_token)
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/org/roles",
                json={"name": "私建角色", "permission_ids": []},
                headers=_auth(client, emp_token),
            ).status_code
            == 403
        )

    def test_member_cannot_disable_self_via_admin_api(self, client, tenant_a):
        members = client.get(
            "/api/org/members", headers=_auth(client, tenant_a["access_token"])
        ).json()["items"]
        admin_membership = next(
            m for m in members if m["email"] == "admin@a.com"
        )
        resp = client.patch(
            f"/api/org/members/{admin_membership['membership_id']}",
            json={"status": "disabled"},
            headers=_auth(client, tenant_a["access_token"]),
        )
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# 工作空间切换
# ---------------------------------------------------------------------------

class TestWorkspaces:
    def test_switch_after_joining_second_tenant(self, client, tenant_a, tenant_b):
        # A 的管理员被邀请加入 B
        inv = client.post(
            "/api/org/invitations",
            json={"email": "admin@a.com"},
            headers=_auth(client, tenant_b["access_token"]),
        ).json()
        resp = client.post(
            "/api/auth/invitations/accept", json={"token": inv["invite_token"]}
        )
        # 已有账号无需密码
        assert resp.status_code == 200
        token = resp.json()["access_token"]

        me = client.get("/api/auth/me", headers=_auth(client, token)).json()
        assert len(me["workspaces"]) == 2

        # 切换到企业 A
        switched = client.post(
            "/api/auth/workspaces/switch", json={"tenant_id": me["workspaces"][0]["tenant_id"] if me["workspaces"][0]["tenant_name"] == "星云科技A" else me["workspaces"][1]["tenant_id"]}, headers=_auth(client, token)
        )
        assert switched.status_code == 200
        new_token = switched.json()["access_token"]
        me2 = client.get("/api/auth/me", headers=_auth(client, new_token)).json()
        assert me2["tenant"]["name"] == "星云科技A"
        assert "org:manage" in me2["permissions"]

        # 切换到未加入的企业被拒绝
        resp = client.post(
            "/api/auth/workspaces/switch", json={"tenant_id": 999999}, headers=_auth(client, token)
        )
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# 密码重置
# ---------------------------------------------------------------------------

class TestPasswordReset:
    @staticmethod
    def _stub_mail(monkeypatch):
        """模拟 SMTP 投递：捕获邮件中的重置 token（接口响应中不得出现）。"""
        from types import SimpleNamespace

        from app.services import auth_service

        sent: list[tuple[str, str]] = []
        monkeypatch.setattr(
            auth_service,
            "get_settings",
            lambda: SimpleNamespace(SMTP_HOST="smtp.test"),
        )
        monkeypatch.setattr(
            auth_service, "send_password_reset_email", lambda email, token: sent.append((email, token))
        )
        return sent

    def test_reset_flow(self, client, monkeypatch):
        sent = self._stub_mail(monkeypatch)
        req = client.post("/api/auth/forgot-password", json={"email": "admin@a.com"})
        assert req.status_code == 200
        # 响应中不得包含重置凭证
        assert "reset_token" not in req.json()
        assert sent and sent[0][0] == "admin@a.com"
        token = sent[0][1]

        resp = client.post(
            "/api/auth/reset-password", json={"token": token, "new_password": "newpass456"}
        )
        assert resp.status_code == 200

        # 旧密码失效，新密码可用，然后改回
        assert (
            client.post(
                "/api/auth/login", json={"email": "admin@a.com", "password": "password123"}
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/auth/login", json={"email": "admin@a.com", "password": "newpass456"}
            ).status_code
            == 200
        )

    def test_reset_token_single_use(self, client, monkeypatch):
        sent = self._stub_mail(monkeypatch)
        client.post("/api/auth/forgot-password", json={"email": "admin@a.com"})
        token = sent[0][1]
        client.post("/api/auth/reset-password", json={"token": token, "new_password": "password123"})
        second = client.post(
            "/api/auth/reset-password", json={"token": token, "new_password": "hack789"}
        )
        assert second.status_code == 422


# ---------------------------------------------------------------------------
# Private 模式
# ---------------------------------------------------------------------------

class TestPrivateMode:
    def test_register_blocked_and_init_works(self, client, monkeypatch):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool

        from app.core.config import get_settings
        from app.core.deployment import get_deployment_context
        from app.db.base import Base
        from app.db import registry  # noqa: F401
        from app.db.session import get_db

        get_settings.cache_clear()
        get_deployment_context.cache_clear()
        monkeypatch.setenv("DEPLOYMENT_MODE", "private")
        get_settings.cache_clear()
        get_deployment_context.cache_clear()

        # 独立内存数据库，模拟全新私有化实例
        eng = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(eng)
        TestSession = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)

        def _override_db():
            session = TestSession()
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

        client.app.dependency_overrides[get_db] = _override_db
        try:
            # 公开注册被拒绝
            resp = client.post(
                "/api/auth/register",
                json={"company_name": "私有企业", "email": "p@p.com", "password": "password123"},
            )
            assert resp.status_code == 403

            # 初始化向导可用
            resp = client.post(
                "/api/system/init",
                json={"company_name": "星云科技有限公司", "admin_email": "root@nebula.com", "admin_password": "password123"},
            )
            assert resp.status_code == 200, resp.text
            assert "access_token" in resp.json()

            # 二次初始化被拒绝
            resp = client.post(
                "/api/system/init",
                json={"company_name": "再来一次", "admin_email": "x@x.com", "admin_password": "password123"},
            )
            assert resp.status_code == 409

            # 状态接口
            status = client.get("/api/system/init-status").json()
            assert status == {"requires_init_wizard": True, "initialized": True}

            # 初始化的管理员可以登录
            resp = client.post(
                "/api/auth/login", json={"email": "root@nebula.com", "password": "password123"}
            )
            assert resp.status_code == 200
        finally:
            client.app.dependency_overrides.pop(get_db, None)
            monkeypatch.undo()
            get_settings.cache_clear()
            get_deployment_context.cache_clear()
            eng.dispose()


# ---------------------------------------------------------------------------
# TenantScope 强制约束
# ---------------------------------------------------------------------------

class TestTenantScope:
    def test_scope_rejects_non_tenant_model(self, db, tenant_a):
        from app.core.context import TenantContext
        from app.db.scoped import TenantScope
        from app.models.role import Permission
        from app.models.tenant import Tenant
        from app.models.user import User

        tenant = db.query(Tenant).first()
        user = db.query(User).filter(User.email == "admin@a.com").first()
        from app.models.membership import Membership

        membership = (
            db.query(Membership).filter(Membership.user_id == user.id).first()
        )
        ctx = TenantContext(user=user, tenant=tenant, membership=membership, permissions=frozenset())
        scope = TenantScope(db, ctx)

        with pytest.raises(TypeError):
            scope.query(Permission)  # 平台级模型，不允许经租户作用域
