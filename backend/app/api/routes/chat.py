"""智能问答路由：会话管理 + SSE 流式回答 + 反馈。

流式事件协议：
  event: sources  data: {citations, conversation_id, user_message_id, demo_mode}
  event: token    data: {delta}
  event: done     data: {message_id, status, latency_ms, usage}
  event: error    data: {message}
客户端中断连接时，服务端保存已生成内容并将消息标记为 stopped。
"""
from __future__ import annotations

import json
import logging
import time

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.context import TenantContext
from app.db.session import SessionLocal, get_db
from app.llm import chat as llm_chat
from app.models.chat import Message
from app.rag.prompt import build_messages
from app.services import chat_service

router = APIRouter(tags=["chat"])
logger = logging.getLogger("app.api.chat")


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    kb_ids: list[int] = Field(min_length=1)


class ConversationRename(BaseModel):
    title: str = Field(min_length=1, max_length=255)


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=2000)


class FeedbackCreate(BaseModel):
    rating: str = Field(pattern="^(like|dislike)$")
    comment: str = Field(default="", max_length=512)


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.get("/chat/conversations")
def list_conversations(
    ctx: TenantContext = Depends(require_permission("chat:use")),
    db: Session = Depends(get_db),
):
    return {"items": chat_service.list_conversations(ctx, db)}


@router.post("/chat/conversations", status_code=201)
def create_conversation(
    body: ConversationCreate,
    ctx: TenantContext = Depends(require_permission("chat:use")),
    db: Session = Depends(get_db),
):
    conv = chat_service.create_conversation(ctx, db, title=body.title, kb_ids=body.kb_ids)
    return {"id": conv.id, "title": conv.title, "kb_ids": json.loads(conv.kb_ids)}


@router.get("/chat/conversations/{conversation_id}")
def get_conversation(
    conversation_id: int,
    ctx: TenantContext = Depends(require_permission("chat:use")),
    db: Session = Depends(get_db),
):
    return chat_service.get_conversation(ctx, db, conversation_id)


@router.patch("/chat/conversations/{conversation_id}")
def rename_conversation(
    conversation_id: int,
    body: ConversationRename,
    ctx: TenantContext = Depends(require_permission("chat:use")),
    db: Session = Depends(get_db),
):
    conv = chat_service.rename_conversation(ctx, db, conversation_id, body.title)
    return {"id": conv.id, "title": conv.title}


@router.delete("/chat/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: int,
    ctx: TenantContext = Depends(require_permission("chat:use")),
    db: Session = Depends(get_db),
):
    chat_service.delete_conversation(ctx, db, conversation_id)
    return {"ok": True}


@router.post("/chat/conversations/{conversation_id}/messages")
def send_message(
    conversation_id: int,
    body: MessageCreate,
    ctx: TenantContext = Depends(require_permission("chat:use")),
    db: Session = Depends(get_db),
):
    started = time.time()
    conv, user_msg, hits, context, history = chat_service.prepare(
        ctx, db, conversation_id, body.content
    )
    citations = chat_service.citations_of(hits)
    assistant = chat_service.create_assistant_placeholder(db, ctx, conv.id)
    db.commit()

    assistant_id = assistant.id
    user_message_id = user_msg.id
    prompt_tokens = chat_service.estimate_tokens(context + body.content)
    demo_mode = llm_chat.is_demo()
    messages = build_messages(body.content, context, history)

    def event_stream():
        # 独立会话：请求级 Session 在流式响应期间不可靠
        llm_chat.pop_usage()  # 清理上一次调用残留的 usage
        session = SessionLocal()
        try:
            yield _sse(
                "sources",
                {
                    "conversation_id": conversation_id,
                    "user_message_id": user_message_id,
                    "citations": citations,
                    "demo_mode": demo_mode,
                },
            )

            if not hits:
                text = chat_service.no_context_answer()
                for i in range(0, len(text), 24):
                    yield _sse("token", {"delta": text[i : i + 24]})
                chat_service.finalize_message(
                    session,
                    assistant_id,
                    text,
                    status="completed",
                    citations=[],
                    latency_ms=chat_service.elapsed_ms(started),
                    prompt_tokens=prompt_tokens,
                    completion_tokens=chat_service.estimate_tokens(text),
                    retrieval_hits=0,
                )
                session.commit()
                yield _sse(
                    "done",
                    {
                        "message_id": assistant_id,
                        "status": "completed",
                        "latency_ms": chat_service.elapsed_ms(started),
                    },
                )
                return

            def on_done(content: str, status: str, error: Exception | None) -> None:
                chat_service.finalize_message(
                    session,
                    assistant_id,
                    content,
                    status=status,
                    citations=citations,
                    latency_ms=chat_service.elapsed_ms(started),
                    prompt_tokens=prompt_tokens,
                    completion_tokens=chat_service.estimate_tokens(content),
                    retrieval_hits=len(citations),
                )
                session.commit()

            for delta in chat_service.stream_answer(messages, on_done=on_done):
                yield _sse("token", {"delta": delta})

            usage = llm_chat.pop_usage() or {}
            yield _sse(
                "done",
                {
                    "message_id": assistant_id,
                    "status": "completed",
                    "latency_ms": chat_service.elapsed_ms(started),
                    "usage": usage,
                },
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("流式回答异常")
            session.rollback()
            yield _sse("error", {"message": str(exc)})
        finally:
            session.close()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/chat/messages/{message_id}/feedback")
def submit_feedback(
    message_id: int,
    body: FeedbackCreate,
    ctx: TenantContext = Depends(require_permission("chat:use")),
    db: Session = Depends(get_db),
):
    msg = (
        db.query(Message)
        .filter(Message.id == message_id, Message.tenant_id == ctx.tenant_id)
        .first()
    )
    if msg is None:
        from app.core.exceptions import NotFoundError

        raise NotFoundError()
    # 只能对自己会话中的消息反馈
    chat_service.get_conversation(ctx, db, msg.conversation_id)
    msg.rating = body.rating
    msg.rating_comment = body.comment
    db.flush()
    return {"id": msg.id, "rating": msg.rating}
