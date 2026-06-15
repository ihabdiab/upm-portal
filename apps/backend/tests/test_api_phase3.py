"""Phase 3 API tests: ui-config, preview limit clamp, and the Explore geo-join round-trip
(KPIs x sites -> duckdb_query transform job -> geo table with lat/lon -> map dashboard)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UPM_DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'control.sqlite3'}")
    monkeypatch.setenv("UPM_DUCKDB_PATH", str(tmp_path / "analytics.duckdb"))
    monkeypatch.setenv("UPM_LANDING_DIR", str(tmp_path / "landing"))
    monkeypatch.setenv("UPM_UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("UPM_SECRET_KEY", "phase3-test-key")
    monkeypatch.setenv("UPM_EXPLORE_PREVIEW_MAX_ROWS", "50")
    monkeypatch.delenv("UPM_REDIS_URL", raising=False)
    monkeypatch.delenv("UPM_BASEMAP_STYLE_URL", raising=False)

    from upm_backend.config import get_settings
    from upm_control_plane import reset_engine, session_scope
    from upm_control_plane.bootstrap import init_db
    from upm_control_plane.crypto import reset_cache
    from upm_dataplane import reset_gateway

    get_settings.cache_clear()
    reset_engine()
    reset_gateway()
    reset_cache()

    from upm_backend.seed import seed_users_and_project

    init_db()
    with session_scope() as session:
        seed_users_and_project(session)

    from upm_backend.main import create_app

    with TestClient(create_app()) as c:
        yield c

    reset_engine()
    reset_gateway()
    get_settings.cache_clear()


def _auth(client, email="builder@upm.com", password="builder12345"):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _load_csv(client, h, name, csv: bytes, table):
    up = client.post("/api/ingest/uploads", headers=h, files={"file": (name, csv, "text/csv")})
    assert up.status_code == 201, up.text
    job = client.post("/api/jobs", headers=h, json={
        "name": f"load_{table}", "source": {"kind": "csv", "upload_id": up.json()["id"], "columns": []},
        "target_table": table, "schedule": {"every": "1d"}, "load_mode": "full",
    })
    assert job.status_code == 201, job.text
    client.post(f"/api/jobs/{job.json()['id']}/run", headers=h)


def test_ui_config_default_offline(client):
    h = _auth(client)
    r = client.get("/api/ui-config", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["basemap_style_url"] is None  # empty => offline fallback


def test_duckdb_preview_limit_clamped(client):
    h = _auth(client)
    _load_csv(client, h, "n.csv", b"v\n" + b"\n".join(str(i).encode() for i in range(200)), "nums")
    sql = 'SELECT "v" FROM "nums"'
    # request 1000, but settings clamp to 50
    r = client.post("/api/duckdb/preview", headers=h, json={"sql": sql, "limit": 1000})
    assert r.status_code == 200, r.text
    assert r.json()["capped_at"] == 50
    assert len(r.json()["rows"]) == 50


def test_explore_geo_join_roundtrip(client):
    h = _auth(client)
    # A KPI table (many rows per site) and a sites geo table.
    _load_csv(client, h, "kpi.csv",
              b"SITE,TRAFFIC\nA,10\nA,30\nB,20\n", "cs_like")
    _load_csv(client, h, "sites.csv",
              b"SITE_ID,LATITUDE,LONGITUDE\nA,30.0,31.0\nB,31.2,29.9\n", "sites_like")

    # The exact SQL the Explore page builds for a join (one point per site).
    sql = (
        'SELECT b."SITE" AS site, any_value(g."LATITUDE") AS lat, '
        'any_value(g."LONGITUDE") AS lon, sum(b."TRAFFIC") AS traffic '
        'FROM "cs_like" b JOIN "sites_like" g ON b."SITE" = g."SITE_ID" GROUP BY b."SITE"'
    )
    prev = client.post("/api/duckdb/preview", headers=h, json={"sql": sql, "limit": 5000})
    assert prev.status_code == 200, prev.text
    rows = {r["site"]: r for r in prev.json()["rows"]}
    assert rows["A"]["traffic"] == 40 and rows["A"]["lat"] == 30.0

    # Save = a duckdb_query transform job that materializes the geo table.
    job = client.post("/api/jobs", headers=h, json={
        "name": "derive_cs_geo", "source": {"kind": "duckdb_query", "duckdb_sql": sql},
        "target_table": "cs_geo", "schedule": {"every": "1d"}, "load_mode": "full",
    })
    assert job.status_code == 201, job.text
    run = client.post(f"/api/jobs/{job.json()['id']}/run", headers=h)
    assert run.status_code == 200 and run.json()["row_count"] == 2

    # The geo table is queryable and carries lat/lon for the map widget.
    detail = client.get("/api/catalog/tables/cs_geo", headers=h).json()
    cols = {c["name"] for c in detail["columns"]}
    assert {"site", "lat", "lon", "traffic"} <= cols

    # A map-widget dashboard persists with viz lat/lon.
    ha = _auth(client, "admin@upm.com", "admin12345")
    pid = client.get("/api/projects", headers=h).json()[0]["id"]
    definition = {"version": 1, "layout": {"cols": 12, "rowHeight": 40}, "widgets": [{
        "id": "m1", "type": "map", "title": "sites",
        "source": {"table": "cs_geo"},
        "query": {"table": "cs_geo", "columns": [], "limit": 5000},
        "viz": {"lat": "lat", "lon": "lon", "weight": "traffic"},
        "grid": {"x": 0, "y": 0, "w": 12, "h": 8},
    }]}
    dash = client.post(f"/api/projects/{pid}/dashboards", headers=ha,
                       json={"name": "Geo", "definition": definition})
    assert dash.status_code == 201, dash.text
    got = client.get(f"/api/dashboards/{dash.json()['id']}", headers=h).json()
    assert got["definition"]["widgets"][0]["type"] == "map"
