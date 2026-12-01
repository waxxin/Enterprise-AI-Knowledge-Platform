"""应用入口。

启动流程：日志 → 配置/部署模式校验 → 异常处理器 → 中间件 → 路由。
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    agent,
    analytics,
    audit,
    auth,
    chat,
    dashboard,
    datasources,
    health,
    kb,
    org,
    system,
)
from app.core.config import get_settings
from app.core.deployment import get_deployment_context
from app.core.handlers import register_exception_handlers
from app.core.logging import setup_logging

logger = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging(level="DEBUG" if get_settings().ENV == "dev" else "INFO")
    settings = get_settings()
    ctx = get_deployment_context()
    logger.info(
        "应用启动: %s v%s | env=%s | deployment_mode=%s",
        settings.APP_NAME, settings.APP_VERSION, settings.ENV, ctx.mode,
    )
    if ctx.is_private:
        logger.info("私有化部署模式：公开注册已关闭，请完成初始化向导")
    yield
    logger.info("应用关闭")


def create_app() -> FastAPI:
    settings = get_settings()
    ctx = get_deployment_context()

    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        lifespan=lifespan,
        docs_url="/api/docs" if settings.ENV != "prod" else None,
        openapi_url="/api/openapi.json" if settings.ENV != "prod" else None,
    )

    # CORS：dev 环境放开本地前端端口
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://localhost:3000"]
        if settings.ENV == "dev"
        else [],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 请求日志（含路径，租户字段阶段三注入）
    @app.middleware("http")
    async def request_log(request: Request, call_next):
        logger.info("%s %s", request.method, request.url.path)
        return await call_next(request)

    register_exception_handlers(app)

    app.include_router(health.router, prefix=settings.API_PREFIX, tags=["system"])
    app.include_router(dashboard.router, prefix=settings.API_PREFIX)
    app.include_router(system.router, prefix=settings.API_PREFIX)
    app.include_router(auth.router, prefix=settings.API_PREFIX)
    app.include_router(org.router, prefix=settings.API_PREFIX)
    app.include_router(kb.router, prefix=settings.API_PREFIX)
    app.include_router(chat.router, prefix=settings.API_PREFIX)
    app.include_router(datasources.router, prefix=settings.API_PREFIX)
    app.include_router(agent.router, prefix=settings.API_PREFIX)
    app.include_router(analytics.router, prefix=settings.API_PREFIX)
    app.include_router(audit.router, prefix=settings.API_PREFIX)

    return app


app = create_app()
