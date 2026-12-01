"""知识库与文档路由。"""
from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_auth_context, require_permission
from app.core.context import TenantContext
from app.db.session import get_db
from app.services import audit_service, document_service, kb_service

router = APIRouter(tags=["kb"])


# ---- 知识库 ----

class KBCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=512)
    category: str = Field(default="", max_length=64)


class KBUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=512)
    category: str | None = Field(default=None, max_length=64)


class KBMemberAdd(BaseModel):
    user_id: int
    role: str = Field(pattern="^(owner|editor|viewer)$")


@router.get("/kb")
def list_kbs(
    keyword: str | None = Query(default=None, max_length=64),
    ctx: TenantContext = Depends(require_permission("kb:read")),
    db: Session = Depends(get_db),
):
    return {"items": kb_service.list_kbs(ctx, db, keyword)}


@router.post("/kb", status_code=201)
def create_kb(
    body: KBCreate,
    ctx: TenantContext = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    kb = kb_service.create_kb(ctx, db, name=body.name, description=body.description, category=body.category)
    return {"id": kb.id, "name": kb.name}


@router.get("/kb/{kb_id}")
def get_kb(
    kb_id: int,
    ctx: TenantContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    return kb_service.get_kb_detail(ctx, db, kb_id)


@router.patch("/kb/{kb_id}")
def update_kb(
    kb_id: int,
    body: KBUpdate,
    ctx: TenantContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    kb = kb_service.update_kb(
        ctx, db, kb_id, name=body.name, description=body.description, category=body.category
    )
    return {"id": kb.id, "name": kb.name, "description": kb.description, "category": kb.category}


@router.delete("/kb/{kb_id}")
def delete_kb(
    kb_id: int,
    request: Request,
    ctx: TenantContext = Depends(require_permission("kb:write")),
    db: Session = Depends(get_db),
):
    # 归档标记；文档级清理随文档删除接口逐个执行，避免误删大量数据
    kb_service.delete_kb(ctx, db, kb_id)
    audit_service.record_from_request(
        db, ctx, request, action="kb.delete", resource_type="kb", resource_id=kb_id
    )
    return {"ok": True}


# ---- 知识库成员 ----

@router.get("/kb/{kb_id}/members")
def list_kb_members(
    kb_id: int,
    ctx: TenantContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    return {"items": kb_service.list_members(ctx, db, kb_id)}


@router.post("/kb/{kb_id}/members", status_code=201)
def add_kb_member(
    kb_id: int,
    body: KBMemberAdd,
    ctx: TenantContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    member = kb_service.add_member(ctx, db, kb_id, user_id=body.user_id, role=body.role)
    return {"user_id": member.user_id, "role": member.role}


@router.delete("/kb/{kb_id}/members/{user_id}")
def remove_kb_member(
    kb_id: int,
    user_id: int,
    ctx: TenantContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    kb_service.remove_member(ctx, db, kb_id, user_id)
    return {"ok": True}


# ---- 文档 ----

@router.get("/kb/{kb_id}/documents")
def list_documents(
    kb_id: int,
    keyword: str | None = Query(default=None, max_length=128),
    status: str | None = Query(default=None, pattern="^(pending|processing|completed|failed)$"),
    ctx: TenantContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    return {"items": document_service.list_documents(ctx, db, kb_id, keyword, status)}


@router.post("/kb/{kb_id}/documents", status_code=201)
async def upload_document(
    kb_id: int,
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    content = await file.read()
    doc = document_service.upload_document(
        ctx, db, kb_id, filename=file.filename or "unnamed", content=content
    )
    return {
        "id": doc.id,
        "title": doc.title,
        "filename": doc.filename,
        "version": doc.version,
        "status": doc.status,
    }


@router.get("/kb/{kb_id}/documents/{doc_id}")
def get_document(
    kb_id: int,
    doc_id: int,
    ctx: TenantContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    return document_service.get_document(ctx, db, kb_id, doc_id)


@router.post("/kb/{kb_id}/documents/{doc_id}/retry")
def retry_document(
    kb_id: int,
    doc_id: int,
    ctx: TenantContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    doc = document_service.retry_document(ctx, db, kb_id, doc_id)
    return {"id": doc.id, "status": doc.status}


@router.delete("/kb/{kb_id}/documents/{doc_id}")
def delete_document(
    kb_id: int,
    doc_id: int,
    request: Request,
    ctx: TenantContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    document_service.delete_document(ctx, db, kb_id, doc_id)
    audit_service.record_from_request(
        db, ctx, request, action="doc.delete", resource_type="document",
        resource_id=doc_id, detail=f"kb_id={kb_id}",
    )
    return {"ok": True}


@router.get("/kb/{kb_id}/documents/{doc_id}/download")
def download_document(
    kb_id: int,
    doc_id: int,
    ctx: TenantContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    from urllib.parse import quote

    filename, content = document_service.download_document(ctx, db, kb_id, doc_id)
    # RFC 5987：中文文件名使用 filename* 编码
    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"
        },
    )
