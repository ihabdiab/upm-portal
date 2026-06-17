"""Ops maintenance (§12): backups (EXPORT DATABASE), recovery, landing-zone retention,
and DuckDB compaction. Used by the `upm` CLI and schedulable as a cron in prod.

All DuckDB access goes through the Gateway (single writer), so these are safe to run
alongside the API in prod (serialized by the Gateway lock). In dev, run with the API stopped.
"""

from __future__ import annotations

import json
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path

from upm_backend.config import Settings


def backup_database(gateway, settings: Settings, dest: str | None = None) -> dict:
    """Snapshot the analytics DB into a timestamped directory and write a manifest.

    Returns the manifest dict. `dest` overrides the auto timestamped path under backup_dir.
    """
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = Path(dest) if dest else Path(settings.backup_dir) / f"backup-{stamp}"
    info = gateway.export_database(str(out))

    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    manifest = {
        "created_at": datetime.now(UTC).isoformat(),
        "duckdb_path": settings.duckdb_path,
        "tables": info["tables"],
        "table_count": info["table_count"],
        "bytes": size,
    }
    (out / "upm_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    manifest["dest"] = str(out)
    return manifest


def restore_database(gateway, src: str) -> dict:
    """Recover from a backup directory (IMPORT DATABASE). Caller must ensure the target
    analytics file is fresh/empty (see the recovery runbook)."""
    src_dir = Path(src)
    if not (src_dir / "schema.sql").exists():
        raise FileNotFoundError(f"{src}: not a DuckDB export (no schema.sql)")
    return gateway.import_database(str(src_dir))


def prune_landing(settings: Settings, keep_days: int | None = None) -> dict:
    """Delete Parquet landing files (the replay log) older than the retention window.

    Returns {removed, bytes_freed, kept}. keep_days<=0 disables pruning (no-op).
    """
    days = settings.landing_retention_days if keep_days is None else keep_days
    landing = Path(settings.landing_dir)
    if days <= 0 or not landing.exists():
        return {"removed": 0, "bytes_freed": 0, "kept": 0, "disabled": days <= 0}

    cutoff = time.time() - days * 86400
    removed = bytes_freed = kept = 0
    for f in landing.rglob("*.parquet"):
        if not f.is_file():
            continue
        if f.stat().st_mtime < cutoff:
            bytes_freed += f.stat().st_size
            f.unlink()
            removed += 1
        else:
            kept += 1
    return {"removed": removed, "bytes_freed": bytes_freed, "kept": kept}


def prune_backups(settings: Settings, keep: int) -> dict:
    """Keep only the `keep` most recent auto backups under backup_dir; delete older ones."""
    root = Path(settings.backup_dir)
    if keep <= 0 or not root.exists():
        return {"removed": 0, "kept": 0}
    backups = sorted(
        (p for p in root.glob("backup-*") if p.is_dir()),
        key=lambda p: p.name, reverse=True,
    )
    removed = 0
    for old in backups[keep:]:
        shutil.rmtree(old, ignore_errors=True)
        removed += 1
    return {"removed": removed, "kept": min(len(backups), keep)}


def compact(gateway) -> dict:
    """CHECKPOINT the DuckDB file (compaction)."""
    gateway.checkpoint()
    return {"ok": True}
