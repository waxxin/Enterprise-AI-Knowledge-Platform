"""密码重置安全测试（P0 修复验证）。

覆盖：
- 忘记密码响应统一且不回显重置凭证（已注册/未注册邮箱一致）
- SMTP 未配置时不生成凭证（不假装已发送）
- 过期 Token / 已用 Token 不可用
- 密码重置后旧 JWT（tv 不匹配）失效
- 无 tv 声明的旧版 JWT 一律拒绝
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.models.invitation import PasswordResetToken
from app.services import auth_service


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _stub_mail(monkeypatch):
    """模拟 SMTP 投递，捕获 (email, token)。"""
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(auth_service, "get_settings", lambda: SimpleNamespace(SMTP_HOST="smtp.test"))
    monkeypatch.setattr(
        auth_service, "send_password_reset_email", lambda email, token: sent.append((email, token))
    )
    return sent


def _register(client, email):
    # 企业名唯一（名称冲突会 409）：由邮箱派生
    resp = client.post(
        "/api/auth/register",
        json={"company_name": f"重置测试{email.split('@')[0]}", "email": email, "password": "password123"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestForgotPasswordResponse:
    def test_no_token_in_response_and_uniform(self, client, monkeypatch):
        sent = _stub_mail(monkeypatch)
        _register(client, "sec.a@example.com")

        r_existing = client.post("/api/auth/forgot-password", json={"email": "sec.a@example.com"})
        r_unknown = client.post("/api/auth/forgot-password", json={"email": "ghost@example.com"})

        assert r_existing.status_code == 200 and r_unknown.status_code == 200
        # 响应必须完全一致（不暴露账号是否存在），且不含任何 token 字段
        assert r_existing.json() == r_unknown.json()
        body = r_existing.text.lower()
        assert "reset_token" not in body and "token" not in body
        # 凭证只投递到已注册邮箱
        assert [s[0] for s in sent] == ["sec.a@example.com"]

    def test_smtp_not_configured_creates_no_token(self, client, db):
        # 默认环境 SMTP 未配置：不得生成凭证，也不得假装已发送
        before = db.query(PasswordResetToken).count()
        r = client.post("/api/auth/forgot-password", json={"email": "sec.a@example.com"})
        assert r.status_code == 200
        assert db.query(PasswordResetToken).count() == before


class TestResetTokenLifecycle:
    def test_expired_token_rejected(self, client, db, monkeypatch):
        sent = _stub_mail(monkeypatch)
        _register(client, "sec.b@example.com")
        client.post("/api/auth/forgot-password", json={"email": "sec.b@example.com"})
        token = sent[-1][1]

        # 直接将过期时间改到过去（模拟超时未使用）
        row = db.query(PasswordResetToken).filter(PasswordResetToken.token == token).one()
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()

        r = client.post(
            "/api/auth/reset-password", json={"token": token, "new_password": "newpass456"}
        )
        assert r.status_code == 422
        # 旧密码仍然有效
        assert (
            client.post(
                "/api/auth/login", json={"email": "sec.b@example.com", "password": "password123"}
            ).status_code
            == 200
        )

    def test_used_token_single_use(self, client, monkeypatch):
        sent = _stub_mail(monkeypatch)
        _register(client, "sec.c@example.com")
        client.post("/api/auth/forgot-password", json={"email": "sec.c@example.com"})
        token = sent[-1][1]
        assert (
            client.post(
                "/api/auth/reset-password", json={"token": token, "new_password": "newpass456"}
            ).status_code
            == 200
        )
        second = client.post(
            "/api/auth/reset-password", json={"token": token, "new_password": "hack789"}
        )
        assert second.status_code == 422


class TestJwtInvalidationAfterReset:
    def test_old_jwt_rejected_after_reset(self, client, monkeypatch):
        sent = _stub_mail(monkeypatch)
        reg = _register(client, "sec.d@example.com")
        old_token = reg["access_token"]

        # 重置前旧 JWT 可用
        assert client.get("/api/auth/me", headers=_auth(old_token)).status_code == 200

        client.post("/api/auth/forgot-password", json={"email": "sec.d@example.com"})
        reset_token = sent[-1][1]
        assert (
            client.post(
                "/api/auth/reset-password", json={"token": reset_token, "new_password": "newpass456"}
            ).status_code
            == 200
        )

        # 重置后旧 JWT 失效（token_version +1，tv 不匹配）
        me = client.get("/api/auth/me", headers=_auth(old_token))
        assert me.status_code == 401

        # 新密码登录签发的新 JWT 可用
        login = client.post(
            "/api/auth/login", json={"email": "sec.d@example.com", "password": "newpass456"}
        )
        assert login.status_code == 200
        assert client.get("/api/auth/me", headers=_auth(login.json()["access_token"])).status_code == 200

    def test_jwt_without_tv_claim_rejected(self, client):
        """伪造缺失 tv 声明的旧版 token：必须拒绝（防止降级绕过）。"""
        from datetime import datetime, timezone, timedelta

        from jose import jwt

        from app.core.config import get_settings

        reg = _register(client, "sec.e@example.com")
        me = client.get("/api/auth/me", headers=_auth(reg["access_token"]))
        user_id = me.json()["user"]["id"]
        tenant_id = me.json()["tenant"]["id"]
        membership_id = me.json()["membership_id"]

        settings = get_settings()
        legacy = jwt.encode(
            {
                "sub": str(user_id),
                "tenant_id": tenant_id,
                "membership_id": membership_id,
                "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
                "iat": datetime.now(timezone.utc),
                # 无 tv 声明
            },
            settings.SECRET_KEY,
            algorithm="HS256",
        )
        assert client.get("/api/auth/me", headers=_auth(legacy)).status_code == 401
