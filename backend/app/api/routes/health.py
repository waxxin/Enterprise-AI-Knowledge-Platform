"""健康检查与系统配置接口（前端据此决定展示哪些入口）。"""
from fastapi import APIRouter
from sqlalchemy import text

from app.core.config import get_settings
from app.core.deployment import get_deployment_context
from app.db.session import engine
from app.services.redis import redis_ping

router = APIRouter()


@router.get("/health")
def health() -> dict:
    """服务存活 + 依赖组件状态。"""
    settings = get_settings()
    db_ok = True
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False

    # Qdrant 探测：仅 qdrant 后端时探测，1.5s 超时，失败一律 down（不抛错、不阻塞 status 判定）
    qdrant_status = "not_configured"
    if settings.VECTOR_BACKEND == "qdrant":
        try:
            import httpx

            resp = httpx.get(
                f"{settings.QDRANT_URL.rstrip('/')}/healthz", timeout=1.5
            )
            qdrant_status = "up" if resp.status_code == 200 else "down"
        except Exception:  # noqa: BLE001
            qdrant_status = "down"

    return {
        "status": "ok" if db_ok else "degraded",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "env": settings.ENV,
        "task_dispatch": settings.TASK_DISPATCH,
        "components": {
            "database": "up" if db_ok else "down",
            "redis": "up" if redis_ping() else "down",
            "qdrant": qdrant_status,
        },
    }


@router.get("/system/config")
def system_config() -> dict:
    """公开的系统配置：前端根据该响应决定注册入口、初始化向导等。"""
    ctx = get_deployment_context()
    settings = get_settings()
    return {
        "deployment_mode": ctx.mode,
        "allow_public_registration": ctx.allow_public_registration,
        "requires_init_wizard": ctx.requires_init_wizard,
        "platform_admin_enabled": ctx.platform_admin_enabled,
        "admin_entry_label": ctx.admin_entry_label,
        "app_name": settings.APP_NAME,
        "version": settings.APP_VERSION,
    }
