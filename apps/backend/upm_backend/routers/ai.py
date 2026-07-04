"""AI assistant API (§13 Phase 5). Provider-agnostic (Anthropic / OpenAI-compatible / local
Ollama), read-only-by-default tool loop with optional save actions. Conversations + long-term
memory are persisted per user. Guardrails: SELECT-only over allow-listed tables, capability
checks on saves, auth required, no write path / no Oracle.
"""

from __future__ import annotations

import json

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from upm_control_plane import session_scope
from upm_control_plane.models import AiConversation, AiMemory, AiMessage
from upm_sql_tools.validate import SqlValidationError, assert_select_only

from upm_backend.ai.agent import run_agent, run_agent_stream
from upm_backend.ai.providers import get_provider
from upm_backend.ai.tools import ToolContext
from upm_backend.config import Settings, get_settings
from upm_backend.db import get_session
from upm_backend.deps import UserContext, get_services, get_user_context
from upm_backend.ratelimit import rate_limited

router = APIRouter(tags=["ai"], prefix="/ai")

_ai_rate_limited = rate_limited("ai", lambda s: s.rate_limit_ai_per_min)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: int | None = None


class MemoryIn(BaseModel):
    content: str = Field(min_length=1, max_length=1000)


class TtsIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


def _voice_headers(settings: Settings) -> dict:
    return {"Authorization": f"Bearer {settings.voice_api_key}"} if settings.voice_api_key else {}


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
def validate_sql(
    body: dict, _: UserContext = Depends(get_user_context), services=Depends(get_services),
) -> dict:
    try:
        assert_select_only(body.get("sql", ""), dialect=services.gateway.dialect,
                           require_bounded=True)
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


# ----- voice (Phase B): proxy to a local OpenAI-compatible STT/TTS server ------

@router.post("/stt")
def speech_to_text(
    file: UploadFile = File(...),
    _: UserContext = Depends(get_user_context),
    settings: Settings = Depends(get_settings),
) -> dict:
    if not settings.voice_base_url:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "voice STT not configured (set UPM_VOICE_BASE_URL)")
    audio = file.file.read()
    try:
        with httpx.Client(timeout=120) as cx:
            r = cx.post(
                f"{settings.voice_base_url}/audio/transcriptions",
                headers=_voice_headers(settings),
                files={"file": (file.filename or "audio.webm", audio, file.content_type or "audio/webm")},
                data={"model": settings.stt_model},
            )
            r.raise_for_status()
            return {"text": r.json().get("text", "")}
    except httpx.HTTPError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"STT failed: {e}")


@router.post("/tts")
def text_to_speech(
    body: TtsIn,
    _: UserContext = Depends(get_user_context),
    settings: Settings = Depends(get_settings),
) -> Response:
    if not settings.voice_base_url:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "voice TTS not configured (set UPM_VOICE_BASE_URL)")
    try:
        with httpx.Client(timeout=120) as cx:
            r = cx.post(
                f"{settings.voice_base_url}/audio/speech",
                headers=_voice_headers(settings),
                json={"model": settings.tts_model, "voice": settings.tts_voice, "input": body.text},
            )
            r.raise_for_status()
    except httpx.HTTPError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"TTS failed: {e}")
    return Response(content=r.content, media_type=r.headers.get("content-type", "audio/mpeg"))


# ----- chat --------------------------------------------------------------------

@router.post("/chat")
def chat(
    body: ChatRequest,
    ctx: UserContext = Depends(get_user_context),
    session: Session = Depends(get_session),
    services=Depends(get_services),
    settings: Settings = Depends(get_settings),
    _rl: None = Depends(_ai_rate_limited),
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


def _sse(obj: dict) -> str:
    return f"data: {json.dumps(obj, default=str)}\n\n"


@router.post("/chat/stream")
def chat_stream(
    body: ChatRequest,
    ctx: UserContext = Depends(get_user_context),
    services=Depends(get_services),
    settings: Settings = Depends(get_settings),
    _rl: None = Depends(_ai_rate_limited),
) -> StreamingResponse:
    """Token-by-token SSE. Streams the final answer live; tool turns run server-side. Persists
    the turn when done (in its own session, since streaming outlives the request scope)."""
    if settings.llm_provider == "none":
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "AI is not configured.")
    try:
        provider = get_provider(settings)
    except RuntimeError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))

    def gen():
        try:
            with session_scope() as s:
                if body.conversation_id is not None:
                    conv = s.get(AiConversation, body.conversation_id)
                    if conv is None or conv.user_id != ctx.user.id:
                        yield _sse({"type": "error", "detail": "conversation not found"})
                        return
                else:
                    conv = AiConversation(user_id=ctx.user.id, title=body.message[:60])
                    s.add(conv)
                    s.flush()
                prior = (
                    s.query(AiMessage).filter(AiMessage.conversation_id == conv.id)
                    .order_by(AiMessage.id).all()
                )
                history = [{"role": m.role, "content": m.content} for m in prior]
                tc = ToolContext(ctx=ctx, session=s, services=services, settings=settings, actions=[])

                yield _sse({"type": "meta", "conversation_id": conv.id})
                reply = ""
                try:
                    for kind, payload in run_agent_stream(
                        provider, tc, history, body.message, settings.llm_max_steps
                    ):
                        if kind == "token":
                            yield _sse({"type": "token", "text": payload})
                        elif kind == "done":
                            reply = payload["reply"]
                            yield _sse({"type": "done", "reply": reply,
                                        "actions": payload["actions"], "conversation_id": conv.id})
                except httpx.HTTPError as e:
                    yield _sse({"type": "error", "detail": f"LLM call failed: {e}"})
                    return

                s.add(AiMessage(conversation_id=conv.id, role="user", content=body.message))
                s.add(AiMessage(conversation_id=conv.id, role="assistant",
                                content=reply, actions=tc.actions or None))
                if conv.title == "New chat":
                    conv.title = body.message[:60]
        except Exception as e:  # noqa: BLE001 - surface as an SSE error, don't 500 mid-stream
            yield _sse({"type": "error", "detail": str(e)})

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})
