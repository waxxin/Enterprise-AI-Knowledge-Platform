"""组织管理路由：部门、角色、成员、邀请。全部经权限校验 + 租户过滤。"""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.api.deps import get_auth_context, require_permission
from app.core.context import TenantContext
from app.db.session import get_db
from app.models.role import Permission
from app.services import auth_service, org_service

router = APIRouter(prefix="/org", tags=["org"])


# ---- 部门 ----

class DepartmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    parent_id: int | None = None


class DepartmentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    parent_id: int | None = None


@router.get("/departments")
def list_departments(
    ctx: TenantContext = Depends(require_permission("kb:read")),
    db: Session = Depends(get_db),
):
    return {"items": org_service.list_departments(ctx, db)}


@router.post("/departments", status_code=201)
def create_department(
    body: DepartmentCreate,
    ctx: TenantContext = Depends(require_permission("org:manage")),
    db: Session = Depends(get_db),
):
    dept = org_service.create_department(ctx, db, name=body.name, parent_id=body.parent_id)
    return {"id": dept.id, "name": dept.name, "parent_id": dept.parent_id}


@router.patch("/departments/{dept_id}")
def update_department(
    dept_id: int,
    body: DepartmentUpdate,
    ctx: TenantContext = Depends(require_permission("org:manage")),
    db: Session = Depends(get_db),
):
    dept = org_service.update_department(
        ctx, db, dept_id, name=body.name, parent_id=body.parent_id
    )
    return {"id": dept.id, "name": dept.name, "parent_id": dept.parent_id}


@router.delete("/departments/{dept_id}")
def delete_department(
    dept_id: int,
    ctx: TenantContext = Depends(require_permission("org:manage")),
    db: Session = Depends(get_db),
):
    org_service.delete_department(ctx, db, dept_id)
    return {"ok": True}


# ---- 角色 ----

class RoleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    description: str = ""
    permission_ids: list[int] = []


class RoleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = None
    permission_ids: list[int] | None = None


@router.get("/permissions")
def list_permissions(
    ctx: TenantContext = Depends(require_permission("org:manage")),
    db: Session = Depends(get_db),
):
    perms = db.query(Permission).order_by(Permission.group, Permission.id).all()
    return {
        "items": [
            {"id": p.id, "code": p.code, "name": p.name, "group": p.group} for p in perms
        ]
    }


@router.get("/roles")
def list_roles(
    ctx: TenantContext = Depends(require_permission("kb:read")),
    db: Session = Depends(get_db),
):
    return {"items": org_service.list_roles(ctx, db)}


@router.post("/roles", status_code=201)
def create_role(
    body: RoleCreate,
    ctx: TenantContext = Depends(require_permission("org:manage")),
    db: Session = Depends(get_db),
):
    role = org_service.create_role(
        ctx, db, name=body.name, description=body.description, permission_ids=body.permission_ids
    )
    return {"id": role.id, "name": role.name}


@router.patch("/roles/{role_id}")
def update_role(
    role_id: int,
    body: RoleUpdate,
    ctx: TenantContext = Depends(require_permission("org:manage")),
    db: Session = Depends(get_db),
):
    role = org_service.update_role(
        ctx, db, role_id, name=body.name, description=body.description,
        permission_ids=body.permission_ids,
    )
    return {"id": role.id, "name": role.name}


@router.delete("/roles/{role_id}")
def delete_role(
    role_id: int,
    ctx: TenantContext = Depends(require_permission("org:manage")),
    db: Session = Depends(get_db),
):
    org_service.delete_role(ctx, db, role_id)
    return {"ok": True}


# ---- 成员 ----

class MemberUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=64)
    status: str | None = None
    role_ids: list[int] | None = None
    department_ids: list[int] | None = None


class InvitationCreate(BaseModel):
    email: EmailStr
    role_id: int | None = None
    department_id: int | None = None


@router.get("/members")
def list_members(
    keyword: str | None = Query(default=None, max_length=64),
    ctx: TenantContext = Depends(require_permission("kb:read")),
    db: Session = Depends(get_db),
):
    return {"items": org_service.list_members(ctx, db, keyword)}


@router.patch("/members/{membership_id}")
def update_member(
    membership_id: int,
    body: MemberUpdate,
    ctx: TenantContext = Depends(require_permission("org:manage")),
    db: Session = Depends(get_db),
):
    return org_service.update_member(
        ctx, db, membership_id,
        display_name=body.display_name, status=body.status,
        role_ids=body.role_ids, department_ids=body.department_ids,
    )


# ---- 邀请 ----

@router.post("/invitations", status_code=201)
def create_invitation(
    body: InvitationCreate,
    ctx: TenantContext = Depends(require_permission("org:invite")),
    db: Session = Depends(get_db),
):
    invitation = auth_service.create_invitation(
        ctx, db, email=body.email, role_id=body.role_id, department_id=body.department_id
    )
    return {
        "id": invitation.id,
        "email": invitation.email,
        "status": invitation.status,
        "expires_at": invitation.expires_at.isoformat(),
        # 演示环境返回邀请凭证；生产环境应发送邮件
        "invite_token": invitation.token,
    }


@router.get("/invitations")
def list_invitations(
    ctx: TenantContext = Depends(require_permission("org:invite")),
    db: Session = Depends(get_db),
):
    from app.db.scoped import TenantScope
    from app.models.invitation import Invitation

    scope = TenantScope(db, ctx)
    items = scope.query(Invitation).order_by(Invitation.id.desc()).all()
    return {
        "items": [
            {
                "id": i.id,
                "email": i.email,
                "status": i.status,
                "role_id": i.role_id,
                "expires_at": i.expires_at.isoformat(),
            }
            for i in items
        ]
    }
