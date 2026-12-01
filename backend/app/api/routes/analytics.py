"""运营分析路由（analytics:view）。"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.context import TenantContext
from app.db.session import get_db
from app.services import analytics_service

router = APIRouter(tags=["analytics"])


@router.get("/analytics/overview")
def overview(
    days: int = Query(default=30, ge=1, le=365),
    ctx: TenantContext = Depends(require_permission("analytics:view")),
    db: Session = Depends(get_db),
):
    return analytics_service.overview(ctx, db, days)


@router.get("/analytics/qa-trend")
def qa_trend(
    days: int = Query(default=14, ge=1, le=90),
    ctx: TenantContext = Depends(require_permission("analytics:view")),
    db: Session = Depends(get_db),
):
    return {"items": analytics_service.qa_trend(ctx, db, days)}


@router.get("/analytics/kb-heat")
def kb_heat(
    days: int = Query(default=30, ge=1, le=365),
    ctx: TenantContext = Depends(require_permission("analytics:view")),
    db: Session = Depends(get_db),
):
    return {"items": analytics_service.kb_heat(ctx, db, days)}


@router.get("/analytics/tokens")
def token_trend(
    days: int = Query(default=14, ge=1, le=90),
    ctx: TenantContext = Depends(require_permission("analytics:view")),
    db: Session = Depends(get_db),
):
    return {"items": analytics_service.token_trend(ctx, db, days)}
