"""Proactive insights API: anomaly detection + an operational briefing.

Read-only and capability-gated (project:view). Powers the assistant's proactive briefing
and the `detect_anomalies` / `get_briefing` agent tools.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from upm_control_plane.models import TableRegistry
from upm_sql_tools.identifiers import IdentifierError

from upm_backend.config import Settings, get_settings
from upm_backend.db import get_session
from upm_backend.deps import UserContext, get_services, require_cap
from upm_backend.insights import briefing, detect_anomalies

router = APIRouter(tags=["insights"], prefix="/insights")


class AnomalyBody(BaseModel):
    table: str
    metric: str
    dimension: str
    agg: str = "sum"
    k: float = Field(default=3.5, ge=1.0, le=10.0)


@router.post("/anomalies")
def anomalies(
    body: AnomalyBody,
    ctx: UserContext = Depends(require_cap("project:view")),
    services=Depends(get_services),
    session: Session = Depends(get_session),
) -> dict:
    if session.get(TableRegistry, body.table) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown table {body.table!r}")
    try:
        result = detect_anomalies(
            services.gateway, body.table, body.metric, body.dimension, agg=body.agg, k=body.k
        )
    except IdentifierError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"invalid identifier: {e}")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"anomaly detection failed: {e}")
    return jsonable_encoder(result)


@router.get("/briefing")
def get_briefing(
    ctx: UserContext = Depends(require_cap("project:view")),
    services=Depends(get_services),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    return jsonable_encoder(briefing(services.gateway, session, settings))


@router.post("/journal")
def write_journal(
    ctx: UserContext = Depends(require_cap("job:author")),
    services=Depends(get_services),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Write today's briefing + one incident note per finding into the Obsidian vault
    (UPM_DOCS_DIR/UPM Journal). Idempotent per day."""
    from upm_backend.vault_writer import VaultNotConfigured
    from upm_backend.vault_writer import write_journal as _write

    try:
        return _write(services.gateway, session, settings)
    except VaultNotConfigured as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
