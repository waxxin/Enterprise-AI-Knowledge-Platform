"""系统路由：初始化向导（Private 模式）。"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.core.deployment import get_deployment_context
from app.db.session import get_db
from app.services import auth_service

router = APIRouter(prefix="/system", tags=["system"])


class InitRequest(BaseModel):
    company_name: str = Field(min_length=2, max_length=128)
    admin_email: EmailStr
    admin_password: str = Field(min_length=8, max_length=64)


@router.get("/init-status")
def init_status(db: Session = Depends(get_db)):
    return auth_service.init_status(db)


@router.post("/init")
def init_instance(body: InitRequest, db: Session = Depends(get_db)):
    """私有化初始化：创建默认企业租户与管理员。仅 Private 模式且未初始化时可用。"""
    if not get_deployment_context().requires_init_wizard:
        from app.core.exceptions import ConflictError

        raise ConflictError("当前实例无需初始化")
    return auth_service.init_instance(
        db, company_name=body.company_name, email=body.admin_email, password=body.admin_password
    )
