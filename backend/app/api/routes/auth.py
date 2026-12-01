"""认证路由：注册、登录、工作空间、密码重置、邀请接受。"""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.api.deps import get_auth_context
from app.core.context import TenantContext
from app.db.session import get_db
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    company_name: str = Field(min_length=2, max_length=128)
    email: EmailStr
    password: str = Field(min_length=8, max_length=64)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    tenant_id: int | None = None


class SwitchWorkspaceRequest(BaseModel):
    tenant_id: int


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=64)


class AcceptInvitationRequest(BaseModel):
    token: str
    password: str | None = Field(default=None, min_length=8, max_length=64)
    display_name: str = Field(default="", max_length=64)


@router.post("/register")
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    """SaaS 企业注册（Private 模式返回 403）。"""
    return auth_service.register_tenant(
        db, company_name=body.company_name, email=body.email, password=body.password
    )


@router.post("/login")
def login(body: LoginRequest, db: Session = Depends(get_db)):
    return auth_service.login(db, email=body.email, password=body.password, tenant_id=body.tenant_id)


@router.post("/forgot-password")
def forgot_password(body: ForgotPasswordRequest, db: Session = Depends(get_db)):
    """请求密码重置。响应统一，不暴露账号是否存在，不返回重置凭证。

    重置凭证仅通过邮件投递；SMTP 未配置时由服务器管理员执行
    scripts/reset_password.py 重置（服务端日志会有明确告警）。
    """
    return auth_service.request_password_reset(db, email=body.email)


@router.post("/reset-password")
def reset_password(body: ResetPasswordRequest, db: Session = Depends(get_db)):
    auth_service.reset_password(db, token=body.token, new_password=body.new_password)
    return {"ok": True}


@router.get("/invitations/preview")
def invitation_preview(token: str = Query(min_length=1, max_length=128), db: Session = Depends(get_db)):
    """按邀请 token 预览邀请信息（公开，供接受邀请页展示与状态区分）。"""
    return auth_service.preview_invitation(db, token=token)


@router.post("/invitations/accept")
def accept_invitation(body: AcceptInvitationRequest, db: Session = Depends(get_db)):
    return auth_service.accept_invitation(
        db, token=body.token, password=body.password, display_name=body.display_name
    )


# ---- 以下接口需要认证 ----


@router.get("/me")
def me(ctx: TenantContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    from app.services.auth_service import _permissions_for_user, list_workspaces

    return {
        "user": {
            "id": ctx.user.id,
            "email": ctx.user.email,
            "display_name": ctx.membership.display_name,
            "status": ctx.user.status,
            "is_platform_admin": ctx.user.is_platform_admin,
        },
        "tenant": {"id": ctx.tenant.id, "name": ctx.tenant.name, "status": ctx.tenant.status},
        "membership_id": ctx.membership.id,
        "permissions": sorted(_permissions_for_user(db, ctx.tenant_id, ctx.user.id)),
        "workspaces": list_workspaces(db, ctx.user),
    }


@router.get("/workspaces")
def workspaces(ctx: TenantContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    return {"workspaces": auth_service.list_workspaces(db, ctx.user)}


@router.post("/workspaces/switch")
def switch_workspace(
    body: SwitchWorkspaceRequest,
    ctx: TenantContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    return auth_service.switch_workspace(db, ctx.user, body.tenant_id)


@router.post("/logout")
def logout(ctx: TenantContext = Depends(get_auth_context)):
    """无状态 JWT：登出由前端清除凭证完成。后续可在 Redis 加黑名单。"""
    return {"ok": True}
