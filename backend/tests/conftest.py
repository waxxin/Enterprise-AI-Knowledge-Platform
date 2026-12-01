"""测试夹具：SQLite 内存库 + TestClient，每个测试独立数据库。"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_all.db")
os.environ.setdefault("DEPLOYMENT_MODE", "saas")
os.environ.setdefault("ENV", "dev")
# 测试环境使用可本地运行的实现
os.environ.setdefault("TASK_DISPATCH", "inline")
os.environ.setdefault("EMBEDDING_PROVIDER", "demo")
# 固定测试向量维度：demo 向量为 256 维；.env 的 VECTOR_DIM(1024) 不得渗入测试
os.environ.setdefault("VECTOR_DIM", "256")
# 固定测试门控阈值：防止 .env 的 RAG_RELEVANCE_* 渗入测试
# （0.60 为 BGE-M3 第一轮校准工作点；cov/span 维持原默认值）
os.environ.setdefault("RAG_RELEVANCE_MIN_COVERAGE", "0.35")
os.environ.setdefault("RAG_RELEVANCE_MIN_SPAN", "0.20")
os.environ.setdefault("RAG_RELEVANCE_MIN_VECTOR", "0.60")
# 测试固定使用 demo LLM：避免 .env 配置了真实 Provider 后跑测试产生真实 API 调用/费用
os.environ.setdefault("LLM_PROVIDER", "demo")
os.environ.setdefault("LLM_REASONING_EFFORT", "")  # 默认不传思考模式参数，测试断言保持确定
os.environ.setdefault("VECTOR_BACKEND", "memory")
os.environ.setdefault("STORAGE_BACKEND", "local")
os.environ.setdefault("LOCAL_STORAGE_DIR", "./data/test_files")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import registry  # noqa: F402, E402
from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture(scope="session")
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
