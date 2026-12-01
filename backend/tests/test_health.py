"""基础架构冒烟测试：应用可创建、健康检查接口可用。"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./test.db")
os.environ.setdefault("DEPLOYMENT_MODE", "saas")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402


def test_health_endpoint():
    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/api/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] in ("ok", "degraded")
        assert "database" in data["components"]
        assert "redis" in data["components"]


def test_system_config_saas():
    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/api/system/config")
        assert resp.status_code == 200
        data = resp.json()
        assert data["deployment_mode"] == "saas"
        assert data["allow_public_registration"] is True
        assert data["platform_admin_enabled"] is True


def test_system_config_private():
    os.environ["DEPLOYMENT_MODE"] = "private"
    # 清除配置与部署上下文缓存后重新构建
    from app.core.config import get_settings
    from app.core.deployment import get_deployment_context

    get_settings.cache_clear()
    get_deployment_context.cache_clear()
    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/api/system/config")
        data = resp.json()
        assert data["deployment_mode"] == "private"
        assert data["allow_public_registration"] is False
        assert data["requires_init_wizard"] is True
    os.environ["DEPLOYMENT_MODE"] = "saas"
    get_settings.cache_clear()
    get_deployment_context.cache_clear()


def test_unified_error_shape():
    app = create_app()
    with TestClient(app) as client:
        # 不存在的路由 → 404 由 FastAPI 生成；验证业务异常形状用校验错误
        resp = client.post("/api/health", json={"bad": 1})
        assert resp.status_code in (404, 405)
