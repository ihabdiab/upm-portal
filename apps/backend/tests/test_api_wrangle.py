"""Wrangler API tests: column profiling + distribution + compile-to-transform-job."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UPM_DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'control.sqlite3'}")
    monkeypatch.setenv("UPM_DUCKDB_PATH", str(tmp_path / "analytics.duckdb"))
    monkeypatch.setenv("UPM_LANDING_DIR", str(tmp_path / "landing"))
    monkeypatch.setenv("UPM_UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("UPM_SECRET_KEY", "wrangle-test-key")
    monkeypatch.delenv("UPM_REDIS_URL", raising=False)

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
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _load(client, h):
    csv = b"region,traffic\nNorth,10\nNorth,30\nSouth,\n"  # South has a missing traffic
    up = client.post("/api/ingest/uploads", headers=h, files={"file": ("wr.csv", csv, "text/csv")})
    job = client.post("/api/jobs", headers=h, json={
        "name": "load_wr", "source": {"kind": "csv", "upload_id": up.json()["id"], "columns": []},
        "target_table": "wr", "schedule": {"every": "1d"}, "load_mode": "full",
    })
    client.post(f"/api/jobs/{job.json()['id']}/run", headers=h)


def test_profile_and_distribution(client):
    h = _auth(client)
    _load(client, h)
    sql = 'SELECT * FROM "wr"'

    prof = client.post("/api/wrangle/profile", headers=h, json={"sql": sql})
    assert prof.status_code == 200, prof.text
    body = prof.json()
    assert body["row_count"] == 3
    by = {c["name"]: c for c in body["columns"]}
    assert by["region"]["distinct"] == 2 and by["region"]["nulls"] == 0
    t = by["traffic"]
    assert t["numeric"] is True and t["nulls"] == 1
    assert float(t["min"]) == 10 and float(t["max"]) == 30 and float(t["mean"]) == 20

    cat = client.post("/api/wrangle/column", headers=h, json={"sql": sql, "column": "region"})
    assert cat.json()["kind"] == "categorical"
    assert {v["value"]: v["count"] for v in cat.json()["values"]} == {"North": 2, "South": 1}

    numd = client.post("/api/wrangle/column", headers=h,
                       json={"sql": sql, "column": "traffic", "numeric": True})
    assert numd.json()["kind"] == "numeric"
    assert sum(b["count"] for b in numd.json()["bins"]) == 2  # two non-null numeric values


def test_profile_rejects_non_select(client):
    h = _auth(client)
    _load(client, h)
    bad = client.post("/api/wrangle/profile", headers=h, json={"sql": "DROP TABLE wr"})
    assert bad.status_code == 400


def test_wrangle_compiled_transform_saves_job(client):
    h = _auth(client)
    _load(client, h)
    # The SQL the Wrangle op-stack would compile for: filter traffic > 10, derive a column.
    sql = (
        'SELECT *, ("traffic" * 2) AS dbl FROM '
        '(SELECT * FROM (SELECT * FROM "wr") WHERE "traffic" > 10)'
    )
    prev = client.post("/api/duckdb/preview", headers=h, json={"sql": sql})
    assert prev.status_code == 200, prev.text
    assert len(prev.json()["rows"]) == 1  # only North,30

    job = client.post("/api/jobs", headers=h, json={
        "name": "wrangle_wr_clean", "source": {"kind": "duckdb_query", "duckdb_sql": sql},
        "target_table": "wr_clean", "schedule": {"every": "1d"}, "load_mode": "full",
    })
    assert job.status_code == 201, job.text
    run = client.post(f"/api/jobs/{job.json()['id']}/run", headers=h)
    assert run.status_code == 200 and run.json()["row_count"] == 1
    detail = client.get("/api/catalog/tables/wr_clean", headers=h).json()
    assert "dbl" in {c["name"] for c in detail["columns"]}
