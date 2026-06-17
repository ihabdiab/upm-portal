"""Ops maintenance: backup (EXPORT DATABASE) -> restore (IMPORT DATABASE) round-trip,
landing-zone retention pruning, and backup rotation. All via the Gateway (single writer).
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("UPM_DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'control.sqlite3'}")
    monkeypatch.setenv("UPM_DUCKDB_PATH", str(tmp_path / "analytics.duckdb"))
    monkeypatch.setenv("UPM_LANDING_DIR", str(tmp_path / "landing"))
    monkeypatch.setenv("UPM_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.delenv("UPM_REDIS_URL", raising=False)

    from upm_backend.config import get_settings
    from upm_control_plane import reset_engine, session_scope
    from upm_control_plane.bootstrap import init_db
    from upm_dataplane import get_gateway, reset_gateway

    get_settings.cache_clear()
    reset_engine()
    reset_gateway()
    init_db()

    # Materialize one demo table through the Gateway.
    from upm_backend.seed import seed_demo
    from upm_ingestion.orchestrator import resolve_job_id, run_job_inline

    with session_scope() as session:
        info = seed_demo(session)
    gw = get_gateway()
    run_job_inline(resolve_job_id(info["jobs"][0]), gateway=gw)

    yield tmp_path, get_settings()

    reset_engine()
    reset_gateway()
    get_settings.cache_clear()


def test_backup_then_restore_roundtrip(env, tmp_path):
    _root, settings = env
    from upm_backend.maintenance import backup_database, restore_database
    from upm_dataplane import get_gateway, reset_gateway

    gw = get_gateway()
    before = gw.row_count("hybrid_cs_cell")
    assert before > 0

    manifest = backup_database(gw, settings)
    dest = Path(manifest["dest"])
    assert (dest / "schema.sql").exists()
    assert (dest / "upm_manifest.json").exists()
    assert "hybrid_cs_cell" in manifest["tables"]
    assert manifest["bytes"] > 0

    # Recover into a fresh analytics file.
    reset_gateway()
    fresh = tmp_path / "restored.duckdb"
    os.environ["UPM_DUCKDB_PATH"] = str(fresh)
    gw2 = get_gateway()
    result = restore_database(gw2, str(dest))
    assert "hybrid_cs_cell" in result["tables"]
    assert gw2.row_count("hybrid_cs_cell") == before


def test_prune_landing_respects_retention(env, tmp_path):
    _root, settings = env
    from upm_backend.maintenance import prune_landing

    landing = Path(settings.landing_dir)
    landing.mkdir(parents=True, exist_ok=True)
    old = landing / "old.parquet"
    new = landing / "new.parquet"
    old.write_bytes(b"x" * 10)
    new.write_bytes(b"y" * 10)
    old_time = time.time() - 30 * 86400  # 30 days old
    os.utime(old, (old_time, old_time))

    res = prune_landing(settings, keep_days=14)
    assert res["removed"] == 1
    assert not old.exists()
    assert new.exists()

    # Disabled when keep_days <= 0.
    assert prune_landing(settings, keep_days=0)["disabled"] is True


def test_prune_backups_keeps_most_recent(env):
    _root, settings = env
    from upm_backend.maintenance import prune_backups

    root = Path(settings.backup_dir)
    root.mkdir(parents=True, exist_ok=True)
    for stamp in ("20240101T000000Z", "20240102T000000Z", "20240103T000000Z"):
        (root / f"backup-{stamp}").mkdir()

    res = prune_backups(settings, keep=2)
    assert res["removed"] == 1
    remaining = sorted(p.name for p in root.glob("backup-*"))
    assert remaining == ["backup-20240102T000000Z", "backup-20240103T000000Z"]
