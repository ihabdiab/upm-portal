"""add knowledge-graph tables (kg_nodes, kg_edges) for GraphRAG

Additive: create_all has checkfirst=True, so this only creates the new tables.

Revision ID: 0004_knowledge_graph
Revises: 0003_ai_memory
Create Date: 2026-06-17
"""

from __future__ import annotations

from alembic import op
from upm_control_plane import models  # noqa: F401  (populate metadata)
from upm_control_plane.base import Base

revision = "0004_knowledge_graph"
down_revision = "0003_ai_memory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    Base.metadata.create_all(bind=op.get_bind())  # checkfirst=True -> only missing tables


def downgrade() -> None:
    bind = op.get_bind()
    for t in ("kg_edges", "kg_nodes"):
        Base.metadata.tables[t].drop(bind=bind, checkfirst=True)
