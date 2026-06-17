"""add assistant memory tables (ai_conversations, ai_messages, ai_memory)

Additive: create_all has checkfirst=True, so this only creates the new tables.

Revision ID: 0003_ai_memory
Revises: 0002_connections_uploads
Create Date: 2026-06-16
"""

from __future__ import annotations

from alembic import op
from upm_control_plane import models  # noqa: F401  (populate metadata)
from upm_control_plane.base import Base

revision = "0003_ai_memory"
down_revision = "0002_connections_uploads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    Base.metadata.create_all(bind=op.get_bind())  # checkfirst=True -> only missing tables


def downgrade() -> None:
    bind = op.get_bind()
    for t in ("ai_messages", "ai_memory", "ai_conversations"):
        Base.metadata.tables[t].drop(bind=bind, checkfirst=True)
