"""Agent 路由：工具清单、SSE 运行、历史记录。

SSE 事件：step_start → step_end（每个工具）→ token* → done
客户端中断时运行记录标记为 stopped，已产生的工具轨迹保留。
"""
import json
import logging

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.context import TenantContext
from app.db.session import SessionLocal, get_db
from app.services import agent_service

router = APIRouter(tags=["agent"])
logger = logging.getLogger("app.api.agent")


class RunCreate(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    kb_ids: list[int] = Field(default_factory=list, max_length=20)


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.get("/agent/tools")
def list_tools(
    ctx: TenantContext = Depends(require_permission("agent:use")),
    db: Session = Depends(get_db),
):
    return agent_service.list_tools(ctx, db)


@router.get("/agent/runs")
def list_runs(
    limit: int = Query(default=20, ge=1, le=100),
    ctx: TenantContext = Depends(require_permission("agent:use")),
    db: Session = Depends(get_db),
):
    return {"items": agent_service.list_runs(ctx, db, limit)}


@router.get("/agent/runs/{run_id}")
def get_run(
    run_id: int,
    ctx: TenantContext = Depends(require_permission("agent:use")),
    db: Session = Depends(get_db),
):
    return agent_service.get_run(ctx, db, run_id)


@router.post("/agent/runs")
def run_agent(
    body: RunCreate,
    ctx: TenantContext = Depends(require_permission("agent:use")),
    db: Session = Depends(get_db),
):
    run = agent_service.create_run(ctx, db, question=body.question, kb_ids=body.kb_ids)
    run_id = run.id
    db.commit()

    def event_stream():
        # 独立会话：流式期间使用
        session = SessionLocal()
        try:
            for event, payload in agent_service.iterate_run(session, ctx, run_id):
                yield _sse(event, payload)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Agent 流式执行异常")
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
