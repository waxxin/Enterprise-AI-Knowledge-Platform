"""审计日志查询（system:manage，租户内只读）。"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.context import TenantContext
from app.db.session import get_db
from app.services import audit_service

router = APIRouter(tags=["audit"])


@router.get("/audit/logs")
def list_logs(
    action: str | None = Query(default=None, max_length=64),
    status: str | None = Query(default=None, pattern="^(success|failed)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: TenantContext = Depends(require_permission("system:manage")),
    db: Session = Depends(get_db),
):
    return audit_service.list_logs(
        ctx, db, action=action, status=status, page=page, page_size=page_size
    )
