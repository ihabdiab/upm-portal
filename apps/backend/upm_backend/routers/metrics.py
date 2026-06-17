"""Operational visibility (§12): Prometheus /metrics (scrape) + /ops/summary (System Health UI).

Metrics are derived from the control plane (table_registry, job_runs) + freshness, so they
reflect the real pipeline state — including the stale-table gauge the alerting story needs.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session
from upm_control_plane import session_scope
from upm_control_plane.models import JobConfig, JobRun, TableRegistry

from upm_backend.config import Settings, get_settings
from upm_backend.db import get_session
from upm_backend.deps import UserContext, require_cap
from upm_backend.freshness import is_stale, schedule_interval_seconds

router = APIRouter(tags=["ops"])


def _schedule_for(session: Session, reg: TableRegistry) -> dict | None:
    if reg.source_job_id is None:
        return None
    job = session.get(JobConfig, reg.source_job_id)
    return job.schedule if job else None


def _stale(session: Session, reg: TableRegistry, k: float) -> bool:
    interval = schedule_interval_seconds(_schedule_for(session, reg))
    return is_stale(reg.last_load_succeeded_at, interval, k)


@router.get("/metrics")
def metrics(settings: Settings = Depends(get_settings)) -> Response:
    """Prometheus exposition format. Unauthenticated (scrape endpoint, internal network)."""
    lines: list[str] = []

    def emit(name: str, value, typ: str, labels: str = "", help_: str = "") -> None:
        if help_:
            lines.append(f"# HELP {name} {help_}")
            lines.append(f"# TYPE {name} {typ}")
        lines.append(f"{name}{labels} {value}")

    with session_scope() as s:
        regs = s.query(TableRegistry).all()
        stale_flags = {r.table_name: _stale(s, r, settings.stale_k) for r in regs}
        emit("upm_up", 1, "gauge", help_="1 if the backend is up")
        emit("upm_tables_total", len(regs), "gauge", help_="registered tables")
        emit("upm_stale_tables_total", sum(stale_flags.values()), "gauge",
             help_="tables past their freshness budget")
        emit("upm_jobs_total", s.query(JobConfig).count(), "gauge", help_="configured jobs")

        lines.append("# HELP upm_table_rows row count per table")
        lines.append("# TYPE upm_table_rows gauge")
        for r in regs:
            lines.append(f'upm_table_rows{{table="{r.table_name}"}} {r.row_count}')
        lines.append("# HELP upm_table_stale 1 if a table is stale")
        lines.append("# TYPE upm_table_stale gauge")
        for r in regs:
            lines.append(f'upm_table_stale{{table="{r.table_name}"}} {int(stale_flags[r.table_name])}')

        lines.append("# HELP upm_job_runs_total job runs by status")
        lines.append("# TYPE upm_job_runs_total counter")
        by_status: dict[str, int] = {}
        for (status_,) in s.query(JobRun.status).all():
            by_status[status_] = by_status.get(status_, 0) + 1
        for status_, n in by_status.items():
            lines.append(f'upm_job_runs_total{{status="{status_}"}} {n}')

    return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@router.get("/ops/summary")
def ops_summary(
    _: UserContext = Depends(require_cap("job:author")),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Everything the System Health page needs in one call."""
    regs = session.query(TableRegistry).order_by(TableRegistry.table_name).all()
    tables = []
    stale_total = 0
    for r in regs:
        stale = _stale(session, r, settings.stale_k)
        stale_total += int(stale)
        tables.append({
            "table": r.table_name, "row_count": r.row_count,
            "last_load_succeeded_at": r.last_load_succeeded_at,
            "last_load_status": r.last_load_status, "version": r.table_version,
            "is_visible": r.is_visible, "stale": stale,
        })

    runs_q = (
        session.query(JobRun, JobConfig.name)
        .join(JobConfig, JobConfig.id == JobRun.job_config_id)
        .order_by(JobRun.id.desc()).limit(20).all()
    )
    runs = []
    for run, job_name in runs_q:
        dur = None
        if run.started_at and run.finished_at:
            dur = round((run.finished_at - run.started_at).total_seconds(), 2)
        runs.append({
            "id": run.id, "job": job_name, "status": run.status,
            "started_at": run.started_at, "finished_at": run.finished_at,
            "rows_read": run.rows_read, "rows_written": run.rows_written,
            "duration_s": dur, "error": run.error,
        })

    return {
        "mode": "dev" if settings.dev_mode else "prod",
        "source_type": settings.source_type,
        "generated_at": datetime.now(UTC),
        "tables_total": len(regs),
        "stale_total": stale_total,
        "jobs_total": session.query(JobConfig).count(),
        "runs": runs,
        "tables": tables,
    }
