"""Proactive insights: robust anomaly scoring (pure), detect_anomalies over a stub gateway,
and the /insights endpoints over the demo data.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from upm_backend.insights import _robust_scores, detect_anomalies


def test_robust_scores_flags_clear_outlier():
    scores, stats = _robust_scores([1, 2, 3, 4, 5, 1000])
    assert stats["method"] == "median_mad"
    # The last value is a massive high outlier; the rest are tame.
    assert scores[-1] > 10
    assert all(abs(s) < 3.5 for s in scores[:-1])


def test_robust_scores_handles_constant():
    scores, stats = _robust_scores([7, 7, 7, 7])
    assert stats["method"] == "degenerate"
    assert scores == [0.0, 0.0, 0.0, 0.0]


class _StubGateway:
    """Minimal gateway: detect_anomalies only needs execute_read."""

    def __init__(self, rows):
        self._rows = rows

    def execute_read(self, sql, params):
        return ["key", "value"], self._rows


def test_detect_anomalies_with_stub_gateway():
    rows = [{"key": f"r{i}", "value": v}
            for i, v in enumerate([10, 11, 9, 10, 12, 10, 500])]
    res = detect_anomalies(_StubGateway(rows), "t", "metric", "region", agg="sum", k=3.5)
    assert res["groups"] == 7
    assert len(res["anomalies"]) == 1
    top = res["anomalies"][0]
    assert top["value"] == 500.0
    assert top["direction"] == "high"
    assert top["score"] >= 3.5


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


def test_anomalies_endpoint_structure(client):
    token = _login(client, "viewer@upm.com", "viewer12345")
    body = {"table": "hybrid_cs_cell", "metric": "traffic_erl", "dimension": "region"}
    r = client.post("/api/insights/anomalies", headers=_auth(token), json=body)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["table"] == "hybrid_cs_cell"
    assert data["groups"] > 0
    assert "method" in data["stats"]
    assert isinstance(data["anomalies"], list)


def test_anomalies_unknown_table_404(client):
    token = _login(client, "viewer@upm.com", "viewer12345")
    r = client.post("/api/insights/anomalies", headers=_auth(token),
                    json={"table": "nope", "metric": "x", "dimension": "y"})
    assert r.status_code == 404


def test_briefing_endpoint(client):
    token = _login(client, "viewer@upm.com", "viewer12345")
    r = client.get("/api/insights/briefing", headers=_auth(token))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["tables_scanned"] >= 2
    assert isinstance(data["lines"], list) and data["lines"]
    assert "headline" in data
