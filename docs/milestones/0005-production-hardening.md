# Milestone 0005 — Production hardening (the road to a production-ready cut)

**Status:** 🚧 In progress on `main` (builds on 0004 `v0.4.0`)

This milestone collects the work that turns the feature-complete platform into something you can
run and trust in production: operability, proactive intelligence, dashboard UX, and a knowledge
layer. It will be tagged as the **production-ready candidate** when the parts below are done.

## Part 1 — Ops & observability ✅
**Goal:** see the pipeline's real state, get alerted, and recover from disaster.

- **Prometheus `/api/metrics`** (unauthenticated scrape, text exposition) derived from the control
  plane + freshness: `upm_up`, `upm_tables_total`, `upm_stale_tables_total`, `upm_jobs_total`,
  `upm_table_rows{table}`, `upm_table_stale{table}`, `upm_job_runs_total{status}`. The stale-table
  gauge is the alerting lever.
- **`/api/ops/summary`** (cap `job:author`) — one call powering the new **System Health** page
  (`/system`): status cards (tables / stale / jobs / recent failures, mode + source), per-table
  freshness with stale badges, and recent job-run history. Auto-refreshes.
- **Alerting**: `infra/observability/alerts.yml` (backend down, stale tables, per-table stale, job
  failures) loaded by `prometheus.yml`, which now scrapes `backend:8000/api/metrics`.
- **Backups & recovery**: `upm backup [--dest D] [--keep N]` (DuckDB `EXPORT DATABASE` snapshot +
  `upm_manifest.json`, with rotation), `upm restore <dir>` (`IMPORT DATABASE`), and `upm maintain`
  (prune landing Parquet past `UPM_LANDING_RETENTION_DAYS`, then `CHECKPOINT` to compact). All go
  through the single-writer Gateway, so they're consistent with in-flight loads. The
  [recovery runbook](../runbook-recovery.md) is updated to drive these.
- **Compose**: fixed the frontend/kepler host-port collision (kepler → 8088); Prometheus mounts the
  alert rules and depends on the backend; new `UPM_BACKUP_DIR` / `UPM_LANDING_RETENTION_DAYS` knobs.

*Verified:* `test_api_ops.py` (metrics is public + exposes the expected series; `/ops/summary`
gated + correct payload) and `test_maintenance.py` (backup→restore round-trip, landing retention,
backup rotation) green; ruff clean; frontend builds (System Health page); live CLI smoke
(`upm demo` → `upm backup` → `upm maintain`).

## Part 2 — Proactive AI (planned)
Time-series from `DATE_ID`+`HOUR_ID`, anomaly detection, proactive briefings, wake word.

## Part 3 — Dashboard UX (planned)
Drag-and-drop layout, cascading filters, templates/clone.

## Part 4 — GraphRAG knowledge layer (planned)
sites↔cells↔incidents↔docs; optional Obsidian source.

## Then
Tag the production-ready candidate.
