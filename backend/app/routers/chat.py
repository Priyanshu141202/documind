import logging

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, get_db
from app.deps import get_current_user
from app.models import Document, UsageLog, User
from app.schemas import AskRequest, AskResponse, UsageSummary
from app.services import llm, rag
from app.services.usage import estimate_cost, log_usage

log = logging.getLogger("documind")
router = APIRouter(tags=["chat"])


def _explain(exc: Exception) -> str:
    """Turn an LLM error into a message the user can act on."""
    status = getattr(exc, "status", None) or getattr(exc, "status_code", None)
    text = str(exc).lower()
    if status in (401, 403):
        return "The AI provider rejected the API key. Check the key in backend/.env, then restart the API and worker."
    if status == 404:
        return "The AI provider does not know this model name. Check LLM_MODEL (and LLM_BASE_URL) in backend/.env."
    if status == 429:
        return "AI rate limit or free quota reached. Wait a minute and try again."
    if "credit" in text or "billing" in text or "quota" in text:
        return "The AI account has no credit or quota left. Check billing or switch to a free provider in backend/.env."
    return "The AI request failed. Check the API terminal for details."


def _ready_document(db: Session, user: User, document_id: int) -> Document:
    doc = db.get(Document, document_id)
    if doc is None or doc.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    if doc.status != "ready":
        raise HTTPException(status.HTTP_409_CONFLICT, "This document is still being processed")
    if not llm.is_configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "No AI API key is set in backend/.env")
    return doc


@router.post("/ask", response_model=AskResponse)
def ask(body: AskRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Answer a question in one response (no streaming)."""
    doc = _ready_document(db, user, body.document_id)
    try:
        prepared = rag.prepare(db, doc, body.question)
        result = llm.complete(rag.SYSTEM_PROMPT, prepared.user_prompt, max_tokens=900)
    except Exception as exc:
        log.exception("LLM request failed")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, _explain(exc))

    tokens_in = prepared.route_in + result.input_tokens
    tokens_out = prepared.route_out + result.output_tokens
    cost = log_usage(db, user.id, doc.id, "ask", tokens_in, tokens_out)
    return AskResponse(
        answer=result.text,
        route=prepared.route,
        sources=prepared.sources,
        usage={"input_tokens": tokens_in, "output_tokens": tokens_out, "cost_usd": cost},
    )


@router.post("/ask/stream")
def ask_stream(body: AskRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Same as /ask, but streamed with Server-Sent Events.

    Events: route -> sources -> token (many) -> done (usage)   |   error
    """
    doc = _ready_document(db, user, body.document_id)
    prepared = rag.prepare(db, doc, body.question)
    user_id, doc_id = user.id, doc.id

    def event_stream():
        yield rag.sse("route", {"route": prepared.route})
        yield rag.sse("sources", prepared.sources)
        tokens_in, tokens_out = prepared.route_in, prepared.route_out
        try:
            for kind, payload in llm.stream(rag.SYSTEM_PROMPT, prepared.user_prompt):
                if kind == "token":
                    yield rag.sse("token", {"text": payload})
                else:
                    tokens_in += payload[0]
                    tokens_out += payload[1]
        except Exception as exc:
            log.exception("LLM streaming failed")
            yield rag.sse("error", {"message": _explain(exc)})
            return

        with SessionLocal() as session:  # own session: the request's session may already be closed
            cost = log_usage(session, user_id, doc_id, "ask", tokens_in, tokens_out)
        yield rag.sse("done", {"usage": {"input_tokens": tokens_in, "output_tokens": tokens_out, "cost_usd": cost}})

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(event_stream(), media_type="text/event-stream", headers=headers)


@router.get("/usage", response_model=UsageSummary)
def usage(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    totals = db.execute(
        select(
            func.count(UsageLog.id),
            func.coalesce(func.sum(UsageLog.input_tokens), 0),
            func.coalesce(func.sum(UsageLog.output_tokens), 0),
            func.coalesce(func.sum(UsageLog.cost_usd), 0.0),
        ).where(UsageLog.user_id == user.id)
    ).one()
    recent = db.scalars(select(UsageLog).where(UsageLog.user_id == user.id).order_by(UsageLog.id.desc()).limit(10)).all()
    return UsageSummary(requests=totals[0], input_tokens=totals[1], output_tokens=totals[2], cost_usd=totals[3], recent=recent)
