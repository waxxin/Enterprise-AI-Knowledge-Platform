"""知识源路由：CRUD、连通性测试、查询执行、执行记录。

查询/调用/测试均写入审计日志（成功与失败都留痕），失败时先提交审计再抛出。
"""
import json

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.context import TenantContext
from app.db.session import get_db
from app.services import audit_service, datasource_service

router = APIRouter(tags=["datasources"])


def _audit(
    db: Session,
    ctx: TenantContext,
    request: Request,
    *,
    action: str,
    ds_id: int,
    detail: str,
    status: str = "success",
) -> None:
    audit_service.record_from_request(
        db,
        ctx,
        request,
        action=action,
        resource_type="datasource",
        resource_id=ds_id,
        detail=detail,
        status=status,
    )


class DataSourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    type: str = Field(pattern="^(database|api)$")
    description: str = Field(default="", max_length=512)
    config: dict = Field(default_factory=dict)
    secrets: dict = Field(default_factory=dict)


class DataSourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=512)
    status: str | None = Field(default=None, pattern="^(active|disabled)$")
    config: dict | None = None
    secrets: dict | None = None
    # 是否作为 Agent 工具开放（需管理员显式开启）
    agent_enabled: bool | None = None


class DatabaseQuery(BaseModel):
    sql: str = Field(min_length=1, max_length=8000)
    params: dict | None = None
    limit: int | None = Field(default=None, ge=1, le=500)


class ApiCall(BaseModel):
    path: str = Field(default="", max_length=500)
    method: str | None = Field(default=None, pattern="^(GET|POST)$")
    params: dict | None = None
    body: dict | None = None


@router.get("/datasources")
def list_datasources(
    ctx: TenantContext = Depends(require_permission("datasource:use")),
    db: Session = Depends(get_db),
):
    return {"items": datasource_service.list_datasources(ctx, db)}


@router.post("/datasources", status_code=201)
def create_datasource(
    body: DataSourceCreate,
    ctx: TenantContext = Depends(require_permission("datasource:manage")),
    db: Session = Depends(get_db),
):
    ds = datasource_service.create_datasource(
        ctx,
        db,
        name=body.name,
        type=body.type,
        description=body.description,
        config=body.config,
        secrets=body.secrets,
    )
    return datasource_service.get_datasource(ctx, db, ds.id)


@router.get("/datasources/{ds_id}")
def get_datasource(
    ds_id: int,
    ctx: TenantContext = Depends(require_permission("datasource:use")),
    db: Session = Depends(get_db),
):
    return datasource_service.get_datasource(ctx, db, ds_id)


@router.patch("/datasources/{ds_id}")
def update_datasource(
    ds_id: int,
    body: DataSourceUpdate,
    ctx: TenantContext = Depends(require_permission("datasource:manage")),
    db: Session = Depends(get_db),
):
    datasource_service.update_datasource(ctx, db, ds_id, payload=body.model_dump(exclude_none=True))
    return datasource_service.get_datasource(ctx, db, ds_id)


@router.delete("/datasources/{ds_id}")
def delete_datasource(
    ds_id: int,
    ctx: TenantContext = Depends(require_permission("datasource:manage")),
    db: Session = Depends(get_db),
):
    datasource_service.delete_datasource(ctx, db, ds_id)
    return {"ok": True}


@router.post("/datasources/{ds_id}/test")
def test_datasource(
    ds_id: int,
    request: Request,
    ctx: TenantContext = Depends(require_permission("datasource:manage")),
    db: Session = Depends(get_db),
):
    try:
        result = datasource_service.test_datasource(ctx, db, ds_id)
    except Exception as exc:
        _audit(db, ctx, request, action="datasource.test", ds_id=ds_id,
               detail=str(exc)[:300], status="failed")
        db.commit()
        raise
    _audit(db, ctx, request, action="datasource.test", ds_id=ds_id, detail="连通性测试通过")
    return result


@router.post("/datasources/{ds_id}/query")
def query_database(
    ds_id: int,
    body: DatabaseQuery,
    request: Request,
    ctx: TenantContext = Depends(require_permission("datasource:use")),
    db: Session = Depends(get_db),
):
    detail = json.dumps({"sql": body.sql[:300]}, ensure_ascii=False)
    try:
        result = datasource_service.query_database(
            ctx, db, ds_id, sql=body.sql, params=body.params, limit=body.limit
        )
    except Exception as exc:
        _audit(db, ctx, request, action="datasource.query", ds_id=ds_id,
               detail=f"{detail} error={str(exc)[:200]}", status="failed")
        db.commit()
        raise
    _audit(db, ctx, request, action="datasource.query", ds_id=ds_id,
           detail=f"{detail} rows={result['row_count']}")
    return result


@router.post("/datasources/{ds_id}/call")
def call_api(
    ds_id: int,
    body: ApiCall,
    request: Request,
    ctx: TenantContext = Depends(require_permission("datasource:use")),
    db: Session = Depends(get_db),
):
    detail = json.dumps({"path": body.path[:300]}, ensure_ascii=False)
    try:
        result = datasource_service.call_api(
            ctx, db, ds_id, path=body.path, method=body.method, params=body.params, body=body.body
        )
    except Exception as exc:
        _audit(db, ctx, request, action="datasource.call", ds_id=ds_id,
               detail=f"{detail} error={str(exc)[:200]}", status="failed")
        db.commit()
        raise
    _audit(db, ctx, request, action="datasource.call", ds_id=ds_id, detail=detail)
    return result


@router.get("/datasources/{ds_id}/runs")
def list_runs(
    ds_id: int,
    ctx: TenantContext = Depends(require_permission("datasource:use")),
    db: Session = Depends(get_db),
):
    return {"items": datasource_service.list_runs(ctx, db, ds_id)}
