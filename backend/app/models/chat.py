"""问答会话与消息模型。

会话归属到具体用户（user_id），同租户其他成员不可见；
消息保存引用快照，便于文档后续变更后仍可追溯当时依据。
"""
from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin

BigIntPK = BigInteger().with_variant(Integer, "sqlite")
BigInt = BigInteger().with_variant(Integer, "sqlite")


class Conversation(Base, TenantMixin, TimestampMixin):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInt, ForeignKey("users.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="新对话")
    # JSON 数组字符串：["1","2"]
    kb_ids: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Message(Base, TenantMixin, TimestampMixin):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        BigInt, ForeignKey("conversations.id"), nullable=False, index=True
    )
    # user | assistant
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # JSON 数组字符串：引用来源快照
    citations: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    # completed | stopped | failed
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="completed")
    # like | dislike | ''
    rating: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    rating_comment: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retrieval_hits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
