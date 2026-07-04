"""Engine-agnostic gateway contract + shared registry bookkeeping.

`AnalyticsGateway` is the surface every caller (routers, insights, kg, maintenance,
load consumer) is allowed to use. `RegistryMixin` carries the table_registry updates —
freshness and cache invalidation share the `table_version` lever (§10) — so both engines
bump the registry identically by construction.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol, runtime_checkable

from upm_control_plane import session_scope
from upm_control_plane.models import TableRegistry
from upm_shared.catalog import ColumnInfo
from upm_shared.loadcmd import LoadCommand, LoadResult


def _utcnow() -> datetime:
    return datetime.now(UTC)


@runtime_checkable
class AnalyticsGateway(Protocol):
    """What the platform relies on. `dialect` drives SQL generation/validation upstream."""

    dialect: str

    def execute_read(self, sql: str, params: list | None = None) -> tuple[list[str], list[dict]]: ...
    def table_exists(self, table: str) -> bool: ...
    def table_columns(self, table: str) -> list[ColumnInfo]: ...
    def sample_rows(self, table: str, n: int = 20) -> list[dict]: ...
    def row_count(self, table: str) -> int: ...
    def profile_table(self, table: str, *, sample: int = 5) -> dict: ...
    def load(self, cmd: LoadCommand) -> LoadResult: ...
    def checkpoint(self) -> None: ...
    def export_database(self, dest_dir: str) -> dict: ...
    def import_database(self, src_dir: str) -> dict: ...
    def close(self) -> None: ...


class RegistryMixin:
    """table_registry bookkeeping shared by every engine (freshness, §10)."""

    def table_columns(self, table: str) -> list[ColumnInfo]:  # pragma: no cover - engine's
        raise NotImplementedError

    def _registry_row(self, session, table: str) -> TableRegistry:
        row = session.get(TableRegistry, table)
        if row is None:
            row = TableRegistry(table_name=table, table_version=0, row_count=0)
            session.add(row)
            session.flush()
        return row

    def _mark_load_started(self, table: str) -> None:
        with session_scope() as session:
            row = self._registry_row(session, table)
            row.last_load_started_at = _utcnow()
            row.last_load_status = "running"

    def _mark_load_failed(self, table: str) -> None:
        with session_scope() as session:
            row = self._registry_row(session, table)
            row.last_load_status = "failed"

    def _mark_load_succeeded(self, cmd: LoadCommand, new_count: int) -> int:
        schema = {c.name: c.type for c in self.table_columns(cmd.table)}
        with session_scope() as session:
            row = self._registry_row(session, cmd.table)
            row.source_job_id = cmd.job_config_id
            row.schema_json = schema
            row.row_count = new_count
            row.table_version = (row.table_version or 0) + 1
            row.last_load_succeeded_at = _utcnow()
            row.last_load_status = "success"
            if cmd.watermark_value is not None:
                row.last_watermark_value = cmd.watermark_value
            row.is_visible = True
            version = row.table_version
        return version
