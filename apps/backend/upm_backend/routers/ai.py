"""AI assistant API (§13 Phase 5). Provider-agnostic (Anthropic / OpenAI-compatible / local
Ollama), read-only-by-default tool loop with optional save actions. Conversations + long-term
memory are persisted per user. Guardrails: SELECT-only over allow-listed tables, capability
checks on saves, auth required, no write path / no Oracle.
"""

from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from upm_control_plane.models import AiConversation, AiMemory, AiMessage
from upm_sql_tools.validate import SqlValidationError, assert_select_only

from upm_backend.ai.agent import run_agent
from upm_backend.ai.providers import get_provider
from upm_backend.ai.tools import ToolContext
from upm_backend.config import Settings, get_settings
from upm_backend.db import get_session
from upm_backend.deps import UserContext, get_services, get_user_context

router = APIRouter(tags=["ai"], prefix="/ai")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: int | None = None


class MemoryIn(BaseModel):
    content: str = Field(min_length=1, max_length=1000)


def _own_conversation(session: Session, ctx: UserContext, conv_id: int) -> AiConversation:
    conv = session.get(AiConversation, conv_id)
    if conv is None or conv.user_id != ctx.user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "conversation not found")
    return conv


@router.get("/status")
def ai_status(settings: Settings = Depends(get_settings)) -> dict:
    return {
        "enabled": settings.llm_provider != "none",
        "provider": settings.llm_provider,
        "model": settings.llm_model,
    }


@router.post("/sql/validate")
def validate_sql(body: dict, _: UserContext = Depends(get_user_context)) -> dict:
    try:
        assert_select_only(body.get("sql", ""), dialect="duckdb", require_bounded=True)
    except SqlValidationError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    return {"ok": True}


# ----- conversations -----------------------------------------------------------

@router.get("/conversations")
def list_conversations(
    ctx: UserContext = Depends(get_user_context), session: Session = Depends(get_session),
) -> list[dict]:
    rows = (
        session.query(AiConversation)
        .filter(AiConversation.user_id == ctx.user.id)
        .order_by(AiConversation.updated_at.desc())
        .limit(50)
        .all()
    )
    return [{"id": c.id, "title": c.title, "updated_at": c.updated_at} for c in rows]


@router.get("/conversations/{conv_id}")
def get_conversation(
    conv_id: int, ctx: UserContext = Depends(get_user_context),
    session: Session = Depends(get_session),
) -> dict:
    conv = _own_conversation(session, ctx, conv_id)
    msgs = (
        session.query(AiMessage)
        .filter(AiMessage.conversation_id == conv_id)
        .order_by(AiMessage.id).all()
    )
    return {
        "id": conv.id, "title": conv.title,
        "messages": [{"role": m.role, "content": m.content, "actions": m.actions or []} for m in msgs],
    }


@router.delete("/conversations/{conv_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conv_id: int, ctx: UserContext = Depends(get_user_context),
    session: Session = Depends(get_session),
) -> None:
    session.delete(_own_conversation(session, ctx, conv_id))


# ----- long-term memory --------------------------------------------------------

@router.get("/memory")
def list_memory(
    ctx: UserContext = Depends(get_user_context), session: Session = Depends(get_session),
) -> list[dict]:
    rows = (
        session.query(AiMemory).filter(AiMemory.user_id == ctx.user.id)
        .order_by(AiMemory.created_at.desc()).all()
    )
    return [{"id": m.id, "content": m.content, "created_at": m.created_at} for m in rows]


@router.post("/memory", status_code=status.HTTP_201_CREATED)
def add_memory(
    body: MemoryIn, ctx: UserContext = Depends(get_user_context),
    session: Session = Depends(get_session),
) -> dict:
    m = AiMemory(user_id=ctx.user.id, content=body.content)
    session.add(m)
    session.flush()
    return {"id": m.id, "content": m.content}


@router.delete("/memory/{mem_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory(
    mem_id: int, ctx: UserContext = Depends(get_user_context),
    session: Session = Depends(get_session),
) -> None:
    m = session.get(AiMemory, mem_id)
    if m is None or m.user_id != ctx.user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "memory not found")
    session.delete(m)


# ----- chat --------------------------------------------------------------------

@router.post("/chat")
def chat(
    body: ChatRequest,
    ctx: UserContext = Depends(get_user_context),
    session: Session = Depends(get_session),
    services=Depends(get_services),
    settings: Settings = Depends(get_settings),
) -> dict:
    if settings.llm_provider == "none":
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "AI is not configured. Set UPM_LLM_PROVIDER=anthropic|openai (+ key/base url).",
        )
    try:
        provider = get_provider(settings)
    except RuntimeError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))

    # Resolve (or create) the conversation, then load its prior turns as history.
    if body.conversation_id is not None:
        conv = _own_conversation(session, ctx, body.conversation_id)
    else:
        conv = AiConversation(user_id=ctx.user.id, title=body.message[:60])
        session.add(conv)
        session.flush()
    prior = (
        session.query(AiMessage).filter(AiMessage.conversation_id == conv.id)
        .order_by(AiMessage.id).all()
    )
    history = [{"role": m.role, "content": m.content} for m in prior]

    tc = ToolContext(ctx=ctx, session=session, services=services, settings=settings, actions=[])
    try:
        result = run_agent(provider, tc, history, body.message, settings.llm_max_steps)
    except httpx.HTTPStatusError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY,
                            f"LLM provider error {e.response.status_code}")
    except httpx.HTTPError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"LLM call failed: {e}")

    # Persist the turn (user + assistant) so it survives close/reopen.
    session.add(AiMessage(conversation_id=conv.id, role="user", content=body.message))
    session.add(AiMessage(conversation_id=conv.id, role="assistant",
                          content=result["reply"], actions=result["actions"] or None))
    if conv.title == "New chat":
        conv.title = body.message[:60]
    session.flush()

    return {
        "conversation_id": conv.id,
        "reply": result["reply"],
        "actions": result["actions"],
        "provider": settings.llm_provider,
        "model": settings.llm_model,
    }
