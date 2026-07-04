"""Per-user token-bucket rate limiting on /query and the AI chat endpoints."""

from __future__ import annotations

from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def make_client(tmp_path, monkeypatch):
    @contextmanager
    def _make(**env: str):
        monkeypatch.setenv("UPM_DATABASE_URL",
                           f"sqlite+pysqlite:///{tmp_path / 'control.sqlite3'}")
        monkeypatch.setenv("UPM_DUCKDB_PATH", str(tmp_path / "analytics.duckdb"))
        monkeypatch.setenv("UPM_LANDING_DIR", str(tmp_path / "landing"))
        monkeypatch.setenv("UPM_UPLOAD_DIR", str(tmp_path / "uploads"))
        monkeypatch.setenv("UPM_SECRET_KEY", "rl-test-key")
        monkeypatch.setenv("UPM_LLM_PROVIDER", "mock")
        monkeypatch.delenv("UPM_REDIS_URL", raising=False)
        for k, v in env.items():
            monkeypatch.setenv(k, v)

        from upm_backend.config import get_settings
        from upm_backend.ratelimit import reset_buckets
        from upm_control_plane import reset_engine, session_scope
        from upm_control_plane.bootstrap import init_db
        from upm_control_plane.crypto import reset_cache
        from upm_dataplane import reset_gateway

        get_settings.cache_clear()
        reset_engine()
        reset_gateway()
        reset_cache()
        reset_buckets()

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
        reset_buckets()

    return _make


def _auth(client, email="builder@upm.com", password="builder12345"):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _load(client, h):
    csv = b"region,traffic\nNorth,10\nSouth,20\n"
    up = client.post("/api/ingest/uploads", headers=h, files={"file": ("t.csv", csv, "text/csv")})
    job = client.post("/api/jobs", headers=h, json={
        "name": "load_t", "source": {"kind": "csv", "upload_id": up.json()["id"], "columns": []},
        "target_table": "t", "schedule": {"every": "1d"}, "load_mode": "full",
    })
    client.post(f"/api/jobs/{job.json()['id']}/run", headers=h)


def test_query_rate_limit_returns_429_with_retry_after(make_client):
    with make_client(UPM_RATE_LIMIT_QUERY_PER_MIN="2") as c:
        h = _auth(c)
        _load(c, h)
        body = {"table": "t", "page": 1}
        assert c.post("/api/query", headers=h, json=body).status_code == 200
        assert c.post("/api/query", headers=h, json=body).status_code == 200
        r = c.post("/api/query", headers=h, json=body)
        assert r.status_code == 429
        assert int(r.headers["Retry-After"]) >= 1


def test_ai_chat_rate_limit(make_client):
    from upm_backend.ai.providers import LLMResult, set_mock_script

    with make_client(UPM_RATE_LIMIT_AI_PER_MIN="1") as c:
        h = _auth(c)
        set_mock_script([LLMResult(text="hello")])
        assert c.post("/api/ai/chat", headers=h, json={"message": "hi"}).status_code == 200
        r = c.post("/api/ai/chat", headers=h, json={"message": "hi again"})
        assert r.status_code == 429
        assert "Retry-After" in r.headers


def test_zero_disables_rate_limiting(make_client):
    with make_client(UPM_RATE_LIMIT_QUERY_PER_MIN="0") as c:
        h = _auth(c)
        _load(c, h)
        for _ in range(5):
            assert c.post("/api/query", headers=h,
                          json={"table": "t", "page": 1}).status_code == 200


def test_limits_are_per_user(make_client):
    with make_client(UPM_RATE_LIMIT_QUERY_PER_MIN="1") as c:
        hb = _auth(c)
        _load(c, hb)
        body = {"table": "t", "page": 1}
        assert c.post("/api/query", headers=hb, json=body).status_code == 200
        assert c.post("/api/query", headers=hb, json=body).status_code == 429
        # A different user has their own bucket.
        hv = _auth(c, "viewer@upm.com", "viewer12345")
        assert c.post("/api/query", headers=hv, json=body).status_code == 200


def test_token_bucket_unit():
    from upm_backend.ratelimit import TokenBucket

    tb = TokenBucket(2)
    assert tb.acquire(2) == 0.0
    assert tb.acquire(2) == 0.0
    wait = tb.acquire(2)
    assert 0.0 < wait <= 30.0
