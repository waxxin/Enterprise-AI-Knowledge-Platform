"""API 依赖：认证上下文构建、权限校验。

tenant_id 只能来自 JWT（服务端签发），不接受任何前端传入。
"""
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.context import TenantContext, set_context
from app.core.exceptions import AuthError
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.membership import Membership
from app.models.tenant import Tenant
from app.models.user import User

_bearer = HTTPBearer(auto_error=False)


def load_context(db: Session, token: str) -> TenantContext:
    """从 token 构建租户上下文（供依赖与测试复用）。"""
    payload = decode_access_token(token)
    user_id = int(payload["sub"])
    tenant_id = payload.get("tenant_id")
    membership_id = payload.get("membership_id")

    user = db.get(User, user_id)
    if user is None or user.status != "active":
        raise AuthError("账号不存在或已被禁用")

    # Token 版本校验：密码重置后旧 JWT（tv 不匹配或缺失）一律拒绝
    if int(payload.get("tv", -1)) != user.token_version:
        raise AuthError("登录凭证已失效，请重新登录")

    if tenant_id is None or membership_id is None:
        raise AuthError("登录凭证缺少企业身份，请重新登录")

    membership = db.get(Membership, membership_id)
    tenant = db.get(Tenant, tenant_id)
    if (
        membership is None
        or tenant is None
        or membership.tenant_id != tenant_id
        or membership.user_id != user.id
        or membership.status != "active"
        or tenant.status != "active"
    ):
        raise AuthError("企业身份无效或已被禁用，请切换工作空间")

    from app.services.auth_service import _permissions_for_user

    ctx = TenantContext(
        user=user,
        tenant=tenant,
        membership=membership,
        permissions=_permissions_for_user(db, tenant.id, user.id),
    )
    set_context(ctx)
    return ctx


def get_auth_context(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> TenantContext:
    if credentials is None:
        raise AuthError("未认证")
    return load_context(db, credentials.credentials)


def require_permission(code: str):
    """权限校验依赖工厂：require_permission("org:manage")。"""

    def _checker(ctx: TenantContext = Depends(get_auth_context)) -> TenantContext:
        ctx.require(code)
        return ctx

    return _checker
