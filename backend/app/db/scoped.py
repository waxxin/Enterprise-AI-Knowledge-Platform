"""租户作用域：租户实体读写的唯一入口，强制注入 tenant_id。

规则：
1. query/get 只会返回当前租户的数据，其他租户数据表现为"不存在"。
2. add 自动从认证上下文填充 tenant_id，禁止业务代码手工指定。
3. 传入未继承 TenantMixin 的模型立即抛错，防止漏加隔离。
"""
from sqlalchemy.orm import Session

from app.core.context import TenantContext
from app.core.exceptions import PermissionDeniedError
from app.db.base import TenantMixin


class TenantScope:
    def __init__(self, db: Session, ctx: TenantContext):
        if ctx.tenant is None:
            raise PermissionDeniedError("当前身份未关联企业")
        self.db = db
        self.ctx = ctx

    def _check(self, model: type) -> None:
        if not (isinstance(model, type) and issubclass(model, TenantMixin)):
            raise TypeError(f"{model.__name__} 不是租户实体，必须继承 TenantMixin")

    def query(self, model: type):
        self._check(model)
        return self.db.query(model).filter(model.tenant_id == self.ctx.tenant_id)

    def get(self, model: type, obj_id: int):
        """租户内按 id 获取；其他租户的资源返回 None。"""
        return self.query(model).filter(model.id == obj_id).first()

    def get_or_404(self, model: type, obj_id: int):
        obj = self.get(model, obj_id)
        if obj is None:
            from app.core.exceptions import NotFoundError

            raise NotFoundError()
        return obj

    def add(self, obj):
        self._check(type(obj))
        if getattr(obj, "tenant_id", None) is None:
            obj.tenant_id = self.ctx.tenant_id
        elif obj.tenant_id != self.ctx.tenant_id:
            raise PermissionDeniedError("禁止写入其他租户数据")
        self.db.add(obj)
        return obj
