"""Startup guard: prod mode (Redis configured) must refuse to boot with a dev JWT secret."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("UPM_DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'control.sqlite3'}")
    monkeypatch.setenv("UPM_DUCKDB_PATH", str(tmp_path / "analytics.duckdb"))
    monkeypatch.setenv("UPM_LANDING_DIR", str(tmp_path / "landing"))
    monkeypatch.setenv("UPM_UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.delenv("UPM_JWT_SECRET", raising=False)

    from upm_backend.config import get_settings

    get_settings.cache_clear()
    return get_settings


def test_prod_mode_refuses_dev_jwt_secret(tmp_path, monkeypatch):
    get_settings = _env(tmp_path, monkeypatch)
    # Redis URL flips dev_mode off; the client is lazy so no server is needed —
    # the guard fires before build_services touches Redis.
    monkeypatch.setenv("UPM_REDIS_URL", "redis://localhost:6399/0")
    get_settings.cache_clear()

    from upm_backend.main import create_app

    with pytest.raises(RuntimeError, match="UPM_JWT_SECRET"):
        with TestClient(create_app()):
            pass
    get_settings.cache_clear()


def test_dev_mode_boots_with_dev_secret(tmp_path, monkeypatch):
    get_settings = _env(tmp_path, monkeypatch)
    monkeypatch.delenv("UPM_REDIS_URL", raising=False)
    get_settings.cache_clear()

    from upm_control_plane import reset_engine
    from upm_dataplane import reset_gateway

    reset_engine()
    reset_gateway()
    from upm_backend.main import create_app

    with TestClient(create_app()) as c:
        assert c.get("/api/health").status_code == 200
    reset_engine()
    reset_gateway()
    get_settings.cache_clear()


def test_jwt_secret_is_insecure_property():
    from upm_backend.config import Settings

    assert Settings(jwt_secret="dev-insecure-secret-change-me").jwt_secret_is_insecure
    assert Settings(jwt_secret="dev-insecure-change-me-0123456789abcdef").jwt_secret_is_insecure
    assert not Settings(jwt_secret="a-genuinely-strong-secret-0f9d8c7b").jwt_secret_is_insecure
