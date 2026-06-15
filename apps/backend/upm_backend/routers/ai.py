"""AI assistant API (§13 Phase 5). Provider-agnostic (Anthropic / OpenAI-compatible Qwen),
read-only-by-default tool loop with optional save actions. Guardrails: SELECT-only over the
allow-listed tables, capability checks on saves, auth required, no write path / no Oracle.
"""

from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from upm_sql_tools.validate import SqlValidationError, assert_select_only

from upm_backend.ai.agent import run_agent
from upm_backend.ai.providers import get_provider
from upm_backend.ai.tools import ToolContext
from upm_backend.config import Settings, get_settings
from upm_backend.db import get_session
from upm_backend.deps import UserContext, get_services, get_user_context

router = APIRouter(tags=["ai"], prefix="/ai")


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    history: list[ChatMessage] = Field(default_factory=list)


@router.get("/status")
def ai_status(settings: Settings = Depends(get_settings)) -> dict:
    return {
        "enabled": settings.llm_provider != "none",
        "provider": settings.llm_provider,
        "model": settings.llm_model,
    }


@router.post("/sql/validate")
def validate_sql(
    body: dict,
    _: UserContext = Depends(get_user_context),
) -> dict:
    try:
        assert_select_only(body.get("sql", ""), dialect="duckdb", require_bounded=True)
    except SqlValidationError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    return {"ok": True}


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

    tc = ToolContext(ctx=ctx, session=session, services=services, settings=settings, actions=[])
    try:
        result = run_agent(
            provider, tc, [m.model_dump() for m in body.history], body.message, settings.llm_max_steps
        )
    except httpx.HTTPStatusError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY,
                            f"LLM provider error {e.response.status_code}")
    except httpx.HTTPError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"LLM call failed: {e}")

    return {
        "reply": result["reply"],
        "actions": result["actions"],
        "provider": settings.llm_provider,
        "model": settings.llm_model,
    }
