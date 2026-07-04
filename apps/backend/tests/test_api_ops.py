"""Ops endpoints: Prometheus /metrics (unauthenticated scrape) + /ops/summary (System Health).

Reuses the smoke-test bootstrap (seed + run demo jobs inline) so metrics reflect real
pipeline state — registered tables, row counts, and a successful run.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UPM_DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'control.sqlite3'}")
    monkeypatch.setenv("UPM_DUCKDB_PATH", str(tmp_path / "analytics.duckdb"))
    monkeypatch.setenv("UPM_LANDING_DIR", str(tmp_path / "landing"))
    monkeypatch.delenv("UPM_REDIS_URL", raising=False)

    from upm_backend.config import get_settings
    from upm_control_plane import reset_engine, session_scope
    from upm_control_plane.bootstrap import init_db
    from upm_dataplane import get_gateway, reset_gateway

    get_settings.cache_clear()
    reset_engine()
    reset_gateway()

    from upm_backend.seed import seed_demo
    from upm_ingestion.orchestrator import resolve_job_id, run_job_inline

    init_db()
    with session_scope() as session:
        info = seed_demo(session)
    gw = get_gateway()
    for name in info["jobs"]:
        run_job_inline(resolve_job_id(name), gateway=gw)
    reset_gateway()

    from upm_backend.main import create_app

    with TestClient(create_app()) as c:
        yield c

    reset_engine()
    reset_gateway()
    get_settings.cache_clear()


def _login(client, email, password):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_metrics_is_public_and_exposes_expected_series(client):
    r = client.get("/api/metrics")
    assert r.status_code == 200, r.text  # no auth required (scrape endpoint)
    assert r.headers["content-type"].startswith("text/plain")
    body = r.text
    for name in (
        "upm_up",
        "upm_tables_total",
        "upm_stale_tables_total",
        "upm_jobs_total",
        "upm_table_rows",
        "upm_table_stale",
        "upm_job_runs_total",
    ):
        assert name in body, f"missing metric {name}"
    assert "upm_up 1" in body
    # Demo loaded two tables, each with rows and freshly loaded (stale=0).
    assert 'upm_table_rows{table="hybrid_cs_cell"} 588' in body
    assert 'upm_table_stale{table="hybrid_cs_cell"} 0' in body
    # At least one successful run from the inline demo loads.
    assert 'upm_job_runs_total{status="success"}' in body


def test_ops_summary_requires_author_cap(client):
    viewer = _login(client, "viewer@upm.com", "viewer12345")
    assert client.get("/api/ops/summary", headers=_auth(viewer)).status_code == 403


def test_ops_summary_payload(client):
    token = _login(client, "builder@upm.com", "builder12345")
    r = client.get("/api/ops/summary", headers=_auth(token))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["mode"] == "dev"
    assert data["tables_total"] >= 2
    assert data["stale_total"] == 0  # just loaded
    assert data["jobs_total"] == 3  # cs_cell, ps_cell, kpi_daily
    assert any(t["table"] == "hybrid_cs_cell" and t["stale"] is False for t in data["tables"])
    assert any(run["status"] == "success" for run in data["runs"])
