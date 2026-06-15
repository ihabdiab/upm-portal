# Orientation — where you are, what's running, and how to hand this to DevOps

This doc answers the practical questions: *what is actually running on my machine, where is the
data, what do the commands mean, what exactly do I give DevOps, and what changes if we swap
DuckDB for ClickHouse.* The conceptual tour is in [how-it-all-works.md](how-it-all-works.md);
the formal decisions are in [architecture-plan.md](architecture-plan.md).

---

## 1. What folder is "the project"?

Everything is in **one folder**: `d:\upm_portal_2`. There is no hidden install anywhere else.

```
d:\upm_portal_2\
├─ .venv\                  ← the Python environment uv built (all installed Python packages)
├─ control.sqlite3         ← DEV-MODE control plane (users, jobs, dashboards…)  [git-ignored]
├─ data\                   ← DEV-MODE data files                                 [git-ignored]
│   ├─ duckdb\analytics.duckdb   ← THE analytics store (your KPI tables live in this one file)
│   ├─ landing\<table>\<run>.parquet ← every extracted batch (also your replay/backup log)
│   └─ uploads\<uuid>\file.csv       ← CSVs uploaded through the Ingest page
├─ apps\      backend / ingestion / scheduler / frontend     (the four runnable programs)
├─ packages\  shared-schemas / sql-tools / dataplane         (libraries the apps import)
├─ control-plane\          (DB models + migrations — also a library)
├─ infra\compose\          (the Docker deployment definition)
└─ docs\                   (you are here)
```

Delete `control.sqlite3` + `data\` and you have a factory-reset; `uv run upm cs-demo` rebuilds it.

---

## 2. The tools and the anatomy of every command you've typed

| Tool | What it is | In this project |
|---|---|---|
| **uv** | A Python package/environment manager (modern replacement for pip + virtualenv). | Built `.venv\` from the `pyproject.toml` files; `uv run X` means "run `X` **inside** that environment". |
| **upm** | **Our own CLI** — not a public tool. Defined in `apps/backend/pyproject.toml` under `[project.scripts]`; it maps to the Python function `upm_backend.cli:main`. | `upm init-db` · `upm seed` · `upm demo` (synthetic data) · `upm cs-demo` (real CS csv) · `upm load-csv <path> <table>` · `upm run-job <name>` |
| **uvicorn** | An ASGI web server — the engine that takes a Python web app and serves it on a port. | `uvicorn upm_backend.main:app --port 8000` reads as: *import module `upm_backend.main`, take the variable `app` (our FastAPI application), serve it on port 8000*. |
| **npm** | Node.js package manager (uv's equivalent for JavaScript). | `npm install` fills `node_modules\`; `npm run dev` runs the script named `dev` from `apps/frontend/package.json`, which is **vite**. |
| **vite** | The frontend dev server + bundler. | In dev it serves the React app on :5173 and **proxies any `/api/...` request to :8000**. `npm run build` compiles everything to static files in `dist/`. |
| **celery** | Python background-job runner (used only in prod mode). | `celery -A upm_ingestion.celery_app:app worker` = run extraction workers; `celery ... beat` = the scheduler clock. Same `module:variable` anatomy as uvicorn. |
| **alembic** | Database migration tool. | `alembic upgrade head` = "bring the Postgres schema up to the latest version". Runs automatically inside the backend container on boot. |
| **docker compose** | Runs a whole multi-container stack from one YAML file. | `docker compose -f infra/compose/docker-compose.dev.yml --env-file .env up --build` |
| **pytest / ruff** | Test runner / linter. | `uv run pytest` (23 tests) · `uv run ruff check .` |

So: **`uv run upm cs-demo`** = "inside the project's Python environment, run our CLI's `cs-demo`
command". Nothing magical.

---

## 3. The two run modes — what is REAL in each

This is the single biggest source of confusion, so here is the honest table.
The architecture diagram shows the **prod** cast; in **dev mode several characters are played by
stand-ins** so you can run everything in one process with zero servers.

| Role in the architecture | DEV mode (`uv run` + `npm run dev`) | PROD mode (`docker compose up`) |
|---|---|---|
| Control plane (users, jobs, dashboards, registry) | **SQLite** — the file `control.sqlite3` | **PostgreSQL** container (volume `pgdata`) |
| Analytics store (KPI tables) | **DuckDB** — the file `data/duckdb/analytics.duckdb` (real in both!) | Same DuckDB file, inside the `/data` volume |
| Query cache | In-memory dict inside the backend process | **Redis** container |
| Job execution | **Inline** — the backend itself extracts+loads when you click Run | **Celery workers** (separate containers) via Redis |
| Schedule ("every 1h") | Not active (you trigger runs manually) | **Celery Beat + RedBeat** container |
| Load queue (worker → Gateway) | Not needed (same process) | **Redis list**, consumed by the backend |
| Web server | uvicorn on :8000 + vite on :5173 | nginx (built frontend) + uvicorn, behind **Traefik :80** |

**Answers to your direct questions:**

- *"When running `npm run dev` I have DuckDB and Postgres and Redis…?"* — **No.** `npm run dev`
  starts **only the frontend**. The backend (`uvicorn`) is a separate process you start yourself.
  And in dev mode there is **no Postgres and no Redis at all** — SQLite plays Postgres, an
  in-memory dict plays Redis, and the backend plays the worker. Only **two processes** run on
  your machine in dev: one Python (uvicorn = API + Gateway + inline jobs) and one Node (vite).
- *"Are they all Python and TypeScript talking to each other?"* — In dev, the "components"
  (`dataplane`, `control-plane`, `ingestion`…) are **Python packages imported into ONE process**
  — they talk via function calls, not networks. TypeScript (the browser) talks to that process
  over HTTP. In prod, the same packages are distributed into **separate containers** that talk
  over the Docker network. Same code, two shapes — that was a deliberate design goal.
- *"Can I connect to Postgres and get the creds for DuckDB?"* — Two corrections:
  **DuckDB has no credentials** — it is not a server, it's a *file* (like SQLite), opened
  directly by the backend process. And in dev there is no Postgres — the control plane is
  `control.sqlite3`. The control plane never stores DuckDB "creds"; it stores **metadata about**
  DuckDB tables (`table_registry`: row counts, versions, freshness). For prod we don't "move"
  anything: pointing `UPM_DATABASE_URL` at Postgres + running `alembic upgrade head` is the whole
  switch, and Compose does both automatically.

### How to peek inside everything while it's running

```powershell
# KPI tables in DuckDB (read-only, safe while the backend runs):
uv run python -c "import duckdb; c=duckdb.connect('data/duckdb/analytics.duckdb', read_only=True); print(c.execute('SHOW TABLES').fetchall()); print(c.execute('SELECT * FROM cs_cell LIMIT 3').fetchall())"

# Control plane in dev (SQLite):
uv run python -c "import sqlite3; c=sqlite3.connect('control.sqlite3'); print(c.execute('SELECT name, target_table, load_mode FROM job_configs').fetchall())"

# Control plane in prod (Postgres inside compose):
docker compose -f infra/compose/docker-compose.dev.yml exec postgres psql -U upm -d upm -c "SELECT table_name, row_count, table_version FROM table_registry;"

# Or just use the API (works in both modes):  GET /api/catalog/tables   (the Catalog page is this)
# Interactive API docs:                       http://localhost:8000/docs
```

---

## 4. The DevOps handoff — exactly what to provide and why it works

**What DevOps needs from you:** a Linux VM (4+ cores, 16 GB RAM, 100+ GB disk to start) with
**Docker Engine + the compose plugin** installed, plus this repository. That's the entire
dependency list — no Python, no Node, no databases preinstalled.

**Deploy procedure:**

```bash
git clone <repo> && cd upm-portal
cp .env.example .env
# EDIT .env — the three secrets that MUST change:
#   UPM_JWT_SECRET     (signs login tokens)
#   UPM_SECRET_KEY     (encrypts saved connection passwords)
#   POSTGRES_PASSWORD  (the control-plane DB)
docker compose -f infra/compose/docker-compose.dev.yml --env-file .env up -d --build
# verify:
curl http://localhost:8000/api/health     # {"status":"ok",...}
# open http://<vm>/  (Traefik on :80 routes everything)
```

**The runtime topology — what talks to what (and what must NOT):**

```
                         ┌──────────── Traefik :80 (the only public entry) ────────────┐
                         │   /  → frontend        /api → backend                       │
                         ▼                                                             ▼
              frontend (nginx :80)                                      backend (uvicorn :8000)
              static React build                                        ONE replica — owns DuckDB
                                                                          │ opens files in /data:
                                                                          │   duckdb/analytics.duckdb
                                                                          │   landing/  uploads/  exports/
                 postgres :5432  ◄──────────── reads/writes metadata ─────┤
                 (volume: pgdata)◄───┐                                    │
                                     │                                    │
                 redis :6379 ◄───────┼── cache + load-queue + broker ─────┘
                      ▲              │
        ┌─────────────┴───────┐      │
   worker (celery, scale N)   scheduler (beat)
   extracts from sources      fires "run job X" on schedule
   writes Parquet → /data     (reads job_configs via postgres)
   NEVER opens DuckDB ✋

   prometheus :9090 · grafana :3000 (observability, optional)
```

**Why it works after deploy (the boot sequence):**
1. Postgres and Redis start; healthchecks gate everything else.
2. The backend container runs `alembic upgrade head` (creates/updates all control-plane tables),
   then `upm seed` (idempotent demo users/roles/project), then starts uvicorn.
3. The backend opens/creates the DuckDB file in the shared `/data` volume and starts the
   load-consumer thread (listens on the Redis queue).
4. The scheduler syncs `job_configs` rows into RedBeat; on each tick a worker extracts → drops
   Parquet into `/data/landing` → pushes a LoadCommand to Redis → the backend's Gateway loads it.
5. Traefik watches Docker labels and routes `/` and `/api` automatically.

**The two operational rules to write in red ink:**
- **Never scale `backend` beyond 1 replica** while DuckDB is the store (single-writer rule).
  Workers scale freely (`docker compose up -d --scale worker=4`).
- **Back up two things:** the `pgdata` volume (metadata) and `/data` (DuckDB + Parquet replay).
  Even with no DuckDB backup, any table can be rebuilt from `landing/` Parquet without Oracle.

Filesystem note: `appdata` (`/data`) is shared between backend and workers — workers write
Parquet/read uploads there, the backend reads Parquet and owns the DuckDB file inside it.
Kubernetes later: same images; `/data` becomes a PVC pinned with the backend (RWX or co-scheduled),
workers/scheduler become Deployments, Traefik becomes an Ingress. The single-backend constraint
carries over until the ClickHouse decision.

---

## 5. DuckDB → ClickHouse: what would change, and which is better

The architecture was built with this swap in mind — the **Gateway is the seam** (ADR-001/002).

**What changes (contained):**

| Area | Today (DuckDB) | With ClickHouse |
|---|---|---|
| The store itself | A *file* inside the backend; no server, no creds | A real **server container** (port 8123/9000, users/passwords, its own volume + config) |
| `packages/dataplane` | `DuckDBGateway` opens the file, one writer | Rewritten as a thin client (`clickhouse-connect`); the **single-writer lock disappears** |
| Loads | Parquet → staging table → atomic swap | Same Parquet landing (keep it — still your replay log) → `INSERT … FROM` Parquet; swap via `EXCHANGE TABLES` |
| Upserts | `DELETE` by key + insert in one transaction | Different semantics: `ReplacingMergeTree` engine (eventual dedup) or explicit mutations — must be redesigned carefully |
| Read SQL | DuckDB dialect | sql-tools already renders via **sqlglot, which speaks ClickHouse dialect** — small switch |
| Backend scaling | **1 replica max** | Backend scales horizontally; Gateway-as-a-service becomes unnecessary |
| Compose | nothing extra | + clickhouse service, volume, healthcheck, credentials, monitoring |

**What does NOT change:** the API contracts, the frontend, the control plane, the ingest
pathways, RBAC, freshness/caching logic (still keyed by `table_version`), the Parquet landing
zone. That containment is exactly why the Gateway exists.

**Which is better?** For the current reality — single VM, tables in the thousands-to-millions of
rows, a handful of concurrent viewers — **DuckDB is better**: zero ops, zero memory pressure,
instant restore from Parquet. ClickHouse earns its complexity when you hit the ADR-001 triggers:
**~2B+ rows per table, ~50+ concurrent heavy viewers, or ingest throughput beyond one serialized
writer** — then it gives you horizontal scale, replication/HA, and concurrent writes, at the cost
of running and tuning a memory-hungry server (16–32 GB+ for itself). Your instinct in the spec is
right: ship and port the POC on DuckDB; revisit with real row counts and user numbers in hand.

---

## 6. Dashboard concepts: why "group by", and when you don't need it

Take the real `cs_cell` table: **5,724 rows** that share the *same* `DATE_ID` (one row per cell).
If you plot `DATE_ID` (X) vs `TRAFFIC_3G` (Y) raw, the chart draws **5,724 points stacked on the
same X value** — vertical spaghetti, meaningless.

A chart needs **one row per point on the X axis**. There are two ways to get that, and the
builder now shows them as the two explicit choices:

1. **Raw columns** — if your data is *already* one row per point (e.g. a table with one row per
   hour: `DATE_ID, TRAFFIC`), just pick the columns. First selected = X, second = Y. No grouping
   needed. *(This was missing from the builder — added now.)*
2. **Aggregations + Group by** — if many rows share an X value, you must tell SQL how to
   *collapse* them: `avg(TRAFFIC_3G)` **group by** `REGION` means "one bar per region, whose
   height is the average over all that region's cells". Group by `DATE_ID, REGION` on a
   multi-hour table = a line per region over time.

**And the judging tool you asked for:** the builder's live preview now has a **"view result as
table" switch** — flip it to see the exact rows your query returns, decide which chart fits,
flip back. (The ⓘ button on any widget still shows the structured query + executed SQL.)

Rule of thumb: *KPI tile* = 1 aggregation, no group-by (one number). *Bar/pie* = 1 aggregation +
1 group-by. *Line over time* = aggregation + group-by time (+ optional second group-by as the
series). *Table* = anything.

## 7. Chart library + maps (Phase 3)

Charts now render with **Apache ECharts** (replaced Recharts). The builder offers a rich set:
line, bar (grouped/stacked), area, pie/donut, scatter, **heatmap, gauge, radar, funnel, boxplot,
treemap, sunburst** (KPI + table stay bespoke). It was a clean swap because **all rendering lives
in one place** — `apps/frontend/src/components/WidgetRenderer.tsx` + `charts/echartsOption.ts` — and
widget definitions are library-agnostic JSON (`type` + `viz`), so existing dashboards kept working.

**Maps** use **MapLibre GL + deck.gl** (ADR-010): the `map` widget plots lat/lon points or a
heatmap, colored/sized by a KPI. The basemap is configurable (`UPM_BASEMAP_STYLE_URL`) with an
**offline dark-canvas fallback** so points render with zero tiles (air-gapped friendly).

**Explore** (`/explore`, builders): pick a KPI table, join it to a geo table (e.g. `cs_cell` ↔
`sites` on SITE↔SITE_ID), preview on a live map, then **Save** → it creates a `duckdb_query`
**transform job** that materializes the geo table *and* a map dashboard. Exploration → decision →
automated, repeatable flow — the same cycle as the rest of the platform.

Kepler.gl was evaluated and **deferred**: it's mapbox-gl-based (no native MapLibre), Redux-heavy,
and awkward air-gapped. The MapLibre+deck.gl path delivers the capability now; Kepler can be added
later as an optional "power mode" behind the same widget seam. Bundle stays lean: ECharts, deck.gl,
and maplibre are separate lazy/cacheable chunks (the app shell is ~127 kB; maps load only on Explore).

---

## 8. Where we are — the honest status line

```
v1 (a734c37)  Phase 0+1: skeleton + end-to-end MVP (synthetic data, viewer dashboards)
Phase 2 (6681930): Builder UIs, CSV ingestion + schema inference, connection registry, real CS data
Fixes/UX (0d3cbd9, e778323, 411e123): local-run footgun; 3-door Ingest; auto-viz; query inspector;
                           responsive UI; raw-column plotting + table preview
Phase 3 (branch feature/phase3-echarts-maps): ECharts engine (12 plot types) + MapLibre/deck.gl
                           maps + Explore geo round-trip — pending review/merge to main
NEXT (your pick): AI chat (Claude + Qwen, pluggable) · retention jobs · metrics · drag-drop layout ·
                  Kepler power-mode · the ClickHouse decision with real numbers
```

27 automated tests guard the whole pipeline (`uv run pytest`). When in doubt about *anything*
running, three commands tell you the truth: `GET /api/health` (mode + source),
`GET /api/catalog/tables` (what data exists, how fresh), and `git log --oneline` (what's built).
