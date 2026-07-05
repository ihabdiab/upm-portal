"""GraphRAG API: build the knowledge graph and retrieve from it (search / ego / subgraph).

Reads are capability-gated to project:view; (re)building requires job:author.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel
from sqlalchemy.orm import Session
from upm_control_plane.models import KgNode

from upm_backend import kg
from upm_backend.config import Settings, get_settings
from upm_backend.db import get_session
from upm_backend.deps import UserContext, get_services, require_cap

router = APIRouter(tags=["graph"], prefix="/graph")


class BuildBody(BaseModel):
    docs_dir: str | None = None


@router.post("/build")
def build(
    body: BuildBody,
    ctx: UserContext = Depends(require_cap("job:author")),
    services=Depends(get_services),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    # Explicit docs_dir wins; otherwise fall back to the configured vault (UPM_DOCS_DIR).
    return kg.build_graph(
        services.gateway, session, settings, docs_dir=body.docs_dir or settings.docs_dir
    )


@router.get("/stats")
def stats(
    _: UserContext = Depends(require_cap("project:view")),
    session: Session = Depends(get_session),
) -> dict:
    return kg.stats(session)


@router.get("/search")
def search(
    q: str = Query(min_length=1),
    _: UserContext = Depends(require_cap("project:view")),
    session: Session = Depends(get_session),
) -> dict:
    return {"results": jsonable_encoder(kg.search(session, q))}


@router.get("/subgraph")
def subgraph(
    max_nodes: int = Query(default=200, ge=10, le=600),
    _: UserContext = Depends(require_cap("project:view")),
    session: Session = Depends(get_session),
) -> dict:
    return jsonable_encoder(kg.subgraph(session, max_nodes=max_nodes))


@router.get("/node/{node_id:path}/ego")
def node_ego(
    node_id: str,
    depth: int = Query(default=1, ge=1, le=3),
    _: UserContext = Depends(require_cap("project:view")),
    session: Session = Depends(get_session),
) -> dict:
    if session.get(KgNode, node_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown node {node_id!r}")
    return jsonable_encoder(kg.ego(session, node_id, depth=depth))


@router.get("/docsearch")
def docsearch(
    q: str = Query(min_length=1),
    _: UserContext = Depends(require_cap("project:view")),
    session: Session = Depends(get_session),
) -> dict:
    return {"results": jsonable_encoder(kg.doc_search(session, q))}


@router.get("/doc/{node_id:path}")
def get_doc(
    node_id: str,
    _: UserContext = Depends(require_cap("project:view")),
    session: Session = Depends(get_session),
) -> dict:
    doc = kg.doc_get(session, node_id)
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown doc {node_id!r}")
    return jsonable_encoder(doc)
