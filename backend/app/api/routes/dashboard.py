"""工作台首页聚合接口（登录即可，按当前用户可见范围返回）。"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_auth_context
from app.core.context import TenantContext
from app.db.session import get_db
from app.services import dashboard_service

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard/summary")
def dashboard_summary(
    recent_limit: int = Query(default=5, ge=1, le=20),
    ctx: TenantContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict:
    return dashboard_service.summary(ctx, db, recent_limit)
