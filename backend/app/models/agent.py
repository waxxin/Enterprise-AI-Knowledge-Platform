"""Agent 运行记录与审计日志模型。

AgentRun 保存问题、回答、工具步骤（JSON 快照）与 Token/耗时，
用于运营分析与问题复盘；步骤中不含知识源凭证。
AuditLog 记录敏感操作（知识源查询、文档删除、Agent 调用等），
由服务端写入，前端只读。
"""
from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin

BigIntPK = BigInteger().with_variant(Integer, "sqlite")
BigInt = BigInteger().with_variant(Integer, "sqlite")


class AgentRun(Base, TenantMixin, TimestampMixin):
    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInt, ForeignKey("users.id"), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, nullable=False, default="")
    answer: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # completed | failed | running | stopped
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    # JSON 数组：工具调用轨迹（名称/参数摘要/状态/耗时/结果摘要）
    steps: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    # JSON 数组：授权范围内的知识库 id
    kb_ids: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    tool_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # demo | openai_compatible
    model: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str] = mapped_column(String(512), nullable=False, default="")


class AuditLog(Base, TenantMixin, TimestampMixin):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(
        BigInt, ForeignKey("users.id"), nullable=True, index=True
    )
    # 动作码：datasource.query / agent.run / kb.delete / doc.delete ...
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    resource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    # 明细（已脱敏，最多 2000 字符）
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # success | failed
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="success", index=True)
    ip: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    user_agent: Mapped[str] = mapped_column(String(255), nullable=False, default="")
