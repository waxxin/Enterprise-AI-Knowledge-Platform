"""统一配置管理。

所有配置通过环境变量 / .env 文件读取，应用启动时校验。
禁止在业务代码中直接读取 os.environ。
"""
from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- 应用基础 ----
    APP_NAME: str = "Enterprise AI Knowledge Platform"
    APP_VERSION: str = "0.1.0"
    ENV: Literal["dev", "staging", "prod"] = "dev"
    API_PREFIX: str = "/api"
    SECRET_KEY: str = "change-me-in-production"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 12

    # ---- 部署模式（实例级配置，启动后冻结） ----
    DEPLOYMENT_MODE: Literal["saas", "private"] = "saas"

    # ---- 数据库 ----
    # 生产使用 PostgreSQL；本地无 Docker 时可临时使用 SQLite 验证
    DATABASE_URL: str = "postgresql+psycopg://ekmp:ekmp@localhost:5432/ekmp"
    DB_ECHO: bool = False

    # ---- Redis ----
    REDIS_URL: str = "redis://localhost:6379/0"

    # ---- 对象存储 ----
    # local: 本地文件（开发）；minio: MinIO（生产/Compose）
    STORAGE_BACKEND: Literal["local", "minio"] = "local"
    LOCAL_STORAGE_DIR: str = "./data/files"
    MAX_UPLOAD_MB: int = 50
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_BUCKET: str = "ekmp-files"
    MINIO_SECURE: bool = False

    # ---- 向量数据库 ----
    # memory: 内存实现（开发/测试）；qdrant: Qdrant（生产/Compose）
    VECTOR_BACKEND: Literal["memory", "qdrant"] = "memory"
    VECTOR_DIM: int = 256
    VECTOR_COLLECTION: str = "kb_chunks"
    QDRANT_URL: str = "http://localhost:6333"
    QDRANT_API_KEY: str | None = None

    # ---- 文档处理 ----
    CHUNK_SIZE: int = 500      # 字符
    CHUNK_OVERLAP: int = 50    # 字符
    # auto: broker 可用走 Celery，否则本地执行；inline: 始终本地；celery: 强制 Celery
    TASK_DISPATCH: Literal["auto", "inline", "celery"] = "auto"
    # processing 状态超过该秒数视为任务中断（崩溃恢复）；正常运行中的任务不会被误判
    TASK_STALE_SECONDS: int = 1800

    # ---- 检索（RAG） ----
    RETRIEVAL_VECTOR_TOP_K: int = 8
    RETRIEVAL_KEYWORD_TOP_K: int = 8
    RETRIEVAL_FINAL_TOP_K: int = 5
    MAX_CONTEXT_CHARS: int = 6000
    # ---- 检索相关性门控（无关问题拒答，v2） ----
    # 命中 Chunk 需满足任一证据通道，否则被排除出上下文与引用；
    # 全部被排除时上层返回「未在企业知识库中找到相关内容」拒答。
    #   coverage：词级 IDF 加权覆盖率——查询经词表分词（segmenter.py，剔除停用词与
    #             跨词垃圾二元组），df=0 的内容词仅进分母（复合词缺失即降分），
    #             df 高的通用词 idf 低（大 Chunk 常见词不再轻易放行）
    #   span    ：查询与 Chunk 的最长连续公共子串长度 / 查询长度（短语通道）
    #   vector  ：查询与 Chunk 的向量余弦相似度（语义证据通道）
    # 阈值依据 scripts/xy_gate_calib.py 在星云科技五份真实制度 PDF（18 Chunk、
    # 29 个必过问题 + 15 个必拒/对抗问题）上校准：
    #   必拒集合 coverage ≤ 0.32 且 span ≤ 0.15；必过集合 coverage ≥ 0.38 或 span ≥ 0.20。
    # 注意：demo 哈希 Embedding 的余弦分不具备语义区分度（无关问题可达 0.28，
    # 高于部分相关问题的真命中），demo 模式下实际生效的是 coverage/span 通道；
    # 接入真实 Embedding 后需按模型重新校准 RAG_RELEVANCE_MIN_VECTOR（一般
    # 0.35~0.5），使零词汇重叠的语义改写也能通过，并缓解「主题词出现在错误
    # 文档」类词法不可分问题（见 app/rag/relevance.py 模块说明）。
    RAG_RELEVANCE_ENABLED: bool = True
    RAG_RELEVANCE_MIN_COVERAGE: float = 0.35
    RAG_RELEVANCE_MIN_SPAN: float = 0.20
    RAG_RELEVANCE_MIN_VECTOR: float = 0.30
    # simple: 本地启发式重排；后续可扩展为 API 重排模型
    RERANK_PROVIDER: Literal["simple"] = "simple"

    # ---- 知识源（数据库 / API） ----
    DATASOURCE_MAX_ROWS: int = 100          # 单次查询最大返回行数（上限 500）
    DATASOURCE_QUERY_TIMEOUT: int = 10      # 秒
    API_SOURCE_TIMEOUT: int = 10            # 秒
    API_SOURCE_MAX_BYTES: int = 1_000_000   # 响应体上限（1MB）
    API_SOURCE_MAX_REDIRECTS: int = 3
    # 仅测试环境允许访问内网地址；生产环境必须为 false
    SSRF_ALLOW_PRIVATE: bool = False

    # ---- Agent ----
    AGENT_MAX_STEPS: int = 5              # 最大工具调用轮次
    AGENT_TOOL_RESULT_CHARS: int = 4000   # 单个工具结果注入上下文的上限

    # ---- AI 模型（统一由模型适配层读取） ----
    # demo: 确定性哈希向量 / 抽取式回答，仅供开发验证，禁止生产使用
    LLM_PROVIDER: str = "demo"  # demo | openai_compatible
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = ""
    LLM_MODEL: str = ""
    LLM_TEMPERATURE: float = 0.2
    LLM_MAX_TOKENS: int = 1024
    LLM_TIMEOUT_SECONDS: int = 120
    # DeepSeek V4 系列支持思考模式（reasoning tokens 计入 max_tokens 与计费）。
    # 空 = 不传该参数（服务端默认）；"none" = 关闭思考；low/high/max = 开启并设定强度
    LLM_REASONING_EFFORT: str = ""
    EMBEDDING_PROVIDER: str = "demo"  # demo | openai_compatible
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_BASE_URL: str = ""
    EMBEDDING_MODEL: str = ""
    # 批量与容错：分批在 embed_texts 内部完成，失败仅重试当前批次
    EMBEDDING_BATCH_SIZE: int = 16
    EMBEDDING_TIMEOUT_SECONDS: int = 60
    EMBEDDING_MAX_RETRIES: int = 3

    # ---- 邮件（密码重置） ----
    # SMTP_HOST 为空表示未配置邮件服务：重置凭证不生成，由服务器端管理员重置
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""
    SMTP_TLS: bool = True
    # 前端站点地址，用于拼接密码重置链接
    FRONTEND_BASE_URL: str = "http://localhost:5173"

    @model_validator(mode="after")
    def validate_secrets(self) -> "Settings":
        if self.ENV == "prod" and self.SECRET_KEY == "change-me-in-production":
            raise ValueError("生产环境必须配置 SECRET_KEY")
        if (
            self.VECTOR_BACKEND == "qdrant"
            and self.EMBEDDING_PROVIDER == "demo"
            and self.VECTOR_DIM != 256
        ):
            raise ValueError(
                "demo Embedding 固定输出 256 维向量，VECTOR_BACKEND=qdrant 时 "
                f"VECTOR_DIM 必须为 256（当前 {self.VECTOR_DIM}）；"
                "如使用其他 Embedding 模型请设置 EMBEDDING_PROVIDER=openai_compatible"
            )
        if self.EMBEDDING_PROVIDER == "openai_compatible" and not self.EMBEDDING_MODEL.strip():
            raise ValueError("EMBEDDING_PROVIDER=openai_compatible 时必须配置 EMBEDDING_MODEL")
        if self.EMBEDDING_PROVIDER == "openai_compatible" and not self.EMBEDDING_API_KEY.strip():
            raise ValueError(
                "EMBEDDING_PROVIDER=openai_compatible 时必须配置 EMBEDDING_API_KEY"
                "（仅从环境变量或本地 .env 读取，源码中不保存任何密钥）"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
