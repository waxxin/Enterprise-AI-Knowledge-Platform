"""租户上下文。

由认证依赖在请求开始时构建并写入 contextvar，
业务代码只能通过 get_current_context() 获取租户身份，
禁止从请求参数/Header 读取 tenant_id。
"""
from contextvars import ContextVar
from dataclasses import dataclass, field

from app.core.exceptions import AuthError, PermissionDeniedError
from app.models.membership import Membership
from app.models.tenant import Tenant
from app.models.user import User


@dataclass(frozen=True)
class TenantContext:
    user: User
    tenant: Tenant
    membership: Membership
    permissions: frozenset[str] = field(default_factory=frozenset)

    @property
    def tenant_id(self) -> int:
        return self.tenant.id

    def has(self, code: str) -> bool:
        return code in self.permissions

    def require(self, code: str) -> None:
        if not self.has(code):
            raise PermissionDeniedError(f"缺少权限: {code}")


_context: ContextVar[TenantContext | None] = ContextVar("tenant_context", default=None)


def set_context(ctx: TenantContext | None) -> None:
    _context.set(ctx)


def get_current_context() -> TenantContext:
    ctx = _context.get()
    if ctx is None:
        raise AuthError("未认证")
    return ctx


def try_get_context() -> TenantContext | None:
    return _context.get()
