# Deployment & Command Reference

Every command you need to run UPM, for both run modes. Two ways to bring it up:

| Mode | What it is | When to use |
|------|------------|-------------|
| **A — Local (no Docker)** | SQLite control plane + in-process DuckDB Gateway, single process. No Redis/Postgres. | Fastest dev loop, PoC, demos. |
| **B — Docker Compose** | Postgres + Redis + backend + Celery worker + Celery beat + frontend (nginx) + Traefik + Prometheus + Grafana + Kepler. | Prod-shaped / single-host production (§14). |

> The repo ships **one** Compose stack (`infra/compose/docker-compose.dev.yml`) intended as the
> single-host dev/MVP and production stack. "Production" = this same stack with **real secrets**
> set and the [hardening checklist](#production-hardening-checklist) applied. There is no separate
> prod compose file.

Prereqs: [`uv`](https://docs.astral.sh/uv/) + Node ≥ 20 for local; Docker + Docker Compose for the stack.
All shell snippets are PowerShell (Windows). PowerShell 5.1 has no `&&` — run each line separately.

---

## Mode A — Local dev (no Docker)

### One-time setup
```powershell
uv sync                       # create the venv + install all Python workspace members (3.12)
cd apps/frontend ; npm install ; cd ..\..   # frontend deps
```

### Run it (two terminals)
```powershell
# Terminal 1 — backend (hosts the API + in-process Gateway)
uv run upm demo                                    # init DB + seed users + load synthetic data
uv run uvicorn upm_backend.main:app --port 8000    # serve on http://localhost:8000

# Terminal 2 — frontend
cd apps/frontend
npm run dev                                         # http://localhost:5173 (proxies /api -> :8000)
```

### Run it with the AI assistant (Gemma via Ollama)
Local `uv run` ignores `.env` by design (see `apps/backend/upm_backend/config.py`), so the helper
script sets the env vars for you:
```powershell
.\start-local.ps1                                  # boots the API with Gemma wired in
.\start-local.ps1 -Seed                            # also (re)load demo data first
.\start-local.ps1 -Model qwen2.5:7b-instruct       # use a stronger tool-calling model
.\start-local.ps1 -Port 8001                       # serve on a different port
```
Requires Ollama running (`ollama serve`) with the model pulled (`ollama pull gemma4:e4b`).

### Default logins
| Role | Email | Password |
|------|-------|----------|
| Admin | admin@upm.com | `admin12345` |
| Builder | builder@upm.com | `builder12345` |
| Viewer | viewer@upm.com | `viewer12345` |

### Reset local state (start fresh)
```powershell
Remove-Item control.sqlite3 -ErrorAction SilentlyContinue
Remove-Item data -Recurse -Force -ErrorAction SilentlyContinue
uv run upm demo                                     # or: uv run upm cs-demo
```

---

## Mode B — Docker Compose (prod-shaped / production)

### Prepare environment
```powershell
Copy-Item .env.example .env
# Then edit .env and set REAL values (the stack falls back to insecure dev defaults otherwise):
#   UPM_JWT_SECRET   (>= 32 random bytes)
#   UPM_SECRET_KEY   (encrypts saved connection credentials)
#   POSTGRES_PASSWORD, GRAFANA_PASSWORD
#   UPM_LLM_* if you want the AI assistant (Docker: UPM_LLM_BASE_URL=http://host.docker.internal:11434/v1)
```

### Bring the stack up / down
```powershell
$compose = "infra/compose/docker-compose.dev.yml"

docker compose -f $compose --env-file .env up --build          # build + start (foreground)
docker compose -f $compose --env-file .env up --build -d       # start detached (background)
docker compose -f $compose --env-file .env down                # stop + remove containers
docker compose -f $compose --env-file .env down -v             # also wipe volumes (DESTROYS data)
```

On boot the backend automatically runs `alembic upgrade head` (migrate) then `upm seed`, then serves.

### Operate the running stack
```powershell
docker compose -f $compose ps                                  # status of every service
docker compose -f $compose logs -f backend                    # follow one service's logs
docker compose -f $compose logs -f                            # follow all logs
docker compose -f $compose restart backend                    # restart one service
docker compose -f $compose build backend                      # rebuild one image
docker compose -f $compose exec backend sh                    # shell into the backend container
```

> **Do not scale the backend** (`--scale backend=N`). It is the **single** process that owns the
> DuckDB file; multiple writers corrupt it. The worker/scheduler are separate and safe.

### Run UPM CLI commands inside the stack
```powershell
docker compose -f $compose exec backend upm cs-demo           # load the real CS dataset
docker compose -f $compose exec backend upm backup --keep 7   # snapshot DuckDB, keep 7
docker compose -f $compose exec backend upm maintain          # prune landing + compact
```

### Service URLs
| Service | URL |
|---------|-----|
| Frontend (nginx) | http://localhost:8080 — or http://localhost via Traefik |
| API health | http://localhost:8000/api/health |
| Prometheus | http://localhost:9090 |
| Grafana | http://localhost:3000 (admin / `GRAFANA_PASSWORD`) |
| Kepler.gl | http://localhost:8088 |

### Materialize data in this mode
Log in as the Builder → **Run now** on a job. That exercises the real pipeline: Celery worker
extracts → Parquet → enqueues a `LoadCommand` → the backend's Gateway-owning consumer loads it into
DuckDB. (Or wait for the hourly schedule driven by the `scheduler` service.)

---

## UPM CLI reference (`uv run <cmd>` locally, or `exec backend <cmd>` in Docker)

### `upm` — control plane, ingestion, ops
```powershell
uv run upm init-db                       # create tables + seed RBAC
uv run upm seed                          # seed demo users/project/jobs/dashboard (idempotent)
uv run upm run-job <name|id>             # extract + load one job inline (dev)
uv run upm demo                          # init + seed + load both synthetic demo jobs
uv run upm cs-demo [--path P] [--table T]    # ingest the real CS sample CSV + build its dashboard
uv run upm geo-demo [--cs P] [--sites P]     # ingest CS + sites + join -> map dashboard (geospatial)
uv run upm load-csv <path> <table> [--name N]   # ingest any CSV end-to-end (upload + job + run)
uv run upm kg-build [--docs <vault>]     # build the GraphRAG knowledge graph (+ optional docs vault)

# --- data lifecycle / ops ---
uv run upm backup [--dest DIR] [--keep N]    # snapshot analytics DB (EXPORT DATABASE)
uv run upm restore <src-dir>                 # recover analytics DB from a backup (IMPORT DATABASE)
uv run upm maintain [--keep-days N]          # prune old landing Parquet + CHECKPOINT (compaction)
```

### `upm-ingest` — Celery worker path
```powershell
uv run upm-ingest run <job>              # extract + load inline through the Gateway (dev)
uv run upm-ingest enqueue <job>          # extract + push a LoadCommand to Redis (worker path)
```

### `upm-scheduler` — Celery Beat / RedBeat
```powershell
uv run upm-scheduler sync                # push job_configs schedules into RedBeat
```

---

## Testing & build
```powershell
uv run pytest                            # full Python suite (sql-tools, gateway, API smoke, phase-2, AI)
uv run pytest -q apps/backend/tests/test_api_ai.py    # one file
uv run ruff check .                       # lint
cd apps/frontend ; npm run build          # type-check (tsc) + production build
cd apps/frontend ; npm run preview        # serve the built bundle on :5174
```

---

## Port management (free a stuck port on Windows)
```powershell
# Identify + kill whatever listens on a port (repeat per port: 8000 API, 5173 Vite, 8080 frontend)
Get-NetTCPConnection -LocalPort 8000 -State Listen |
  Select-Object -Expand OwningProcess -Unique |
  ForEach-Object { Stop-Process -Id $_ -Force }
```
Ports in use: **8000** API · **5173** Vite dev · **8080** frontend (Docker) · **80** Traefik ·
**9090** Prometheus · **3000** Grafana · **8088** Kepler. (8080 is also Docker Desktop's own backend
port — don't kill that one unless you mean to.)

---

## Production hardening checklist
Before exposing the Compose stack publicly:
- [ ] Set strong `UPM_JWT_SECRET` (≥ 32 bytes) and `UPM_SECRET_KEY` — never ship the dev defaults.
- [ ] Set real `POSTGRES_PASSWORD` and `GRAFANA_PASSWORD`.
- [ ] Restrict `UPM_CORS_ORIGINS` to your real domain(s), not `*`.
- [ ] Put TLS in front of Traefik (or a reverse proxy) and remove host port bindings you don't need.
- [ ] Keep the backend a **single instance** (DuckDB single-writer); scale only worker/scheduler.
- [ ] Schedule `upm maintain` daily and `upm backup --keep 7` for retention + recovery.
- [ ] For real Oracle: set `UPM_SOURCE_TYPE=oracle` + `UPM_ORACLE_DSN/USER/PASSWORD` (read-only account).
- [ ] Back up the `pgdata` and `appdata` Docker volumes (Postgres config + DuckDB/Parquet data).
```
