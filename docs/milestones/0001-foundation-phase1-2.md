# Milestone 0001 — Foundation (v1 MVP + Phase 2)

**Status:** ✅ Shipped on `main`
**Commits:** `a734c37` (v1) · `6681930` (Phase 2) · `0d3cbd9`, `e778323`, `411e123` (fixes/UX) · `d17f47a` (docs)

## Goal
Stand up the whole telecom KPI platform end-to-end on the inviolable principle: **copy Oracle's
data once into a local fast store (DuckDB) and read only from the copy** — then let Builders define
both how data gets in and how it's shown, with Viewers consuming granted dashboards.

## What shipped

**Core pipeline & platform (v1)**
- Single-writer **DuckDB Gateway** (`packages/dataplane`): the only process that writes the analytics
  file; staging → atomic swap; updates a freshness registry on every load.
- Write path: source → **Parquet landing zone** (also the 30-day replay/backup) → Gateway → DuckDB.
  Load modes: full / append / **upsert** (idempotent on replay).
- Read path: FastAPI `/api` → JWT + RBAC → Gateway (read-only) → DuckDB; responses carry
  `data_as_of` + `table_version`; query cache keyed by version; amber "stale" badge in the UI.
- Control plane in **Postgres** (prod) / **SQLite** (dev): users, roles (Admin/Builder/Viewer),
  projects, dashboards, job_configs, job_runs, table_registry, audit_log; Alembic migrations.
- Two run modes from one codebase: **dev** (one process, SQLite, in-memory cache, inline jobs) and
  **prod** (Postgres + Redis + Celery workers + RedBeat scheduler), selected by environment.
- Synthetic source so the pipeline is provable with no Oracle attached.

**Phase 2 — builders + multi-source ingestion**
- **Builders are first-class** (no longer view-only): Jobs Builder + Dashboard Builder UIs.
- Unified **Ingest** menu, three doors into DuckDB, all ending at the same Gateway:
  CSV upload with **automatic schema inference** (DuckDB sniffer) · saved **RDBMS connections**
  (Oracle/Postgres/MySQL/MSSQL/generic, **credentials Fernet-encrypted at rest**, live test probe,
  table introspection) · **DuckDB SQL transform jobs** (Gateway-side, SELECT-only validated).
- **Real CS data loaded** through the CSV path (`upm cs-demo`): 5,724 rows, 98 auto-typed columns,
  with a real-data dashboard — replacing the synthetic dummy data.
- Dashboard Builder: KPI/line/bar/area/pie/scatter/table widgets, aggregation + group-by editor,
  **raw-column plotting** (no forced aggregation), **live preview**, **"view result as table"**
  toggle, and a per-widget **ⓘ inspector** showing the structured query + the exact executed SQL.
- Responsive modern MUI shell; role-aware navigation.

**Quality & ops**
- 23 automated tests (sql-tools guards, Gateway full/upsert idempotency, API smoke, Phase-2 paths,
  CSV inference, credential crypto + URL builder); ruff clean; GitHub Actions CI.
- Docker Compose stack (Postgres, Redis, backend, worker, scheduler, frontend/nginx, Traefik,
  Prometheus, Grafana). Local-vs-Compose `.env` footgun fixed; resilient query cache.

## Verified
`uv run pytest` (23 pass) · `uv run ruff check .` clean · `npm run build` · live API smoke
(login → catalog → query → cache-hit → RBAC denial → job run/history) · real CS ingest verified.

## Docs
[architecture-plan.md](../architecture-plan.md) (decision record) · [how-it-all-works.md](../how-it-all-works.md)
(plain-language tour) · [orientation.md](../orientation.md) (run modes, commands, DevOps handoff,
DuckDB↔ClickHouse analysis) · [adr/](../adr/).
