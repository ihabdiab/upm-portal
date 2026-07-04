# UPM Platform Helm chart

Deploys the full UPM stack: backend (FastAPI), Celery worker + scheduler, frontend (nginx),
plus in-chart Postgres/Redis/ClickHouse (official images — no external chart-repo
dependency, air-gapped friendly) or external endpoints via values.

## Quick start (single-node k3s)

```sh
# Build & import the images (or push to your registry and set image.repository)
docker build -t upm-backend:latest  -f infra/compose/Dockerfile.backend .
docker build -t upm-frontend:latest -f apps/frontend/Dockerfile .

helm install upm infra/helm/upm \
  --set secrets.jwtSecret="$(openssl rand -hex 32)" \
  --set secrets.secretKey="$(openssl rand -hex 32)"
```

`secrets.jwtSecret` is mandatory — the backend **refuses to boot** in prod mode with a
`dev-insecure*` secret. Alembic migrations (+ optional demo seed) run as a pre-install/
pre-upgrade hook.

## Engine modes

| | `analyticsEngine: duckdb` (default) | `analyticsEngine: clickhouse` |
|---|---|---|
| Backend replicas | forced to 1, `Recreate` (file lock) | `backend.replicas` / HPA |
| Analytics storage | `duckdb` PVC | in-chart ClickHouse StatefulSet or `clickhouse.externalHost` |
| Cutover | — | re-run jobs or `upm restore` from a portable backup, then flip the value |

Enable ClickHouse mode:

```sh
helm upgrade upm infra/helm/upm --reuse-values \
  --set analyticsEngine=clickhouse --set clickhouse.enabled=true \
  --set secrets.clickhousePassword="$(openssl rand -hex 16)"
```

## Assistant MCP tools

`config.mcpEnabled=true` + `mcpClickhouse.enabled=true` deploys the read-only
[mcp-clickhouse](https://github.com/ClickHouse/mcp-clickhouse) server (image built from
`infra/compose/Dockerfile.mcp-clickhouse`) and points the backend's `UPM_MCP_SERVERS` at it
with `run_query` denied — the native, validated `run_readonly_sql` stays primary. Users need
the `ai:mcp` capability (Admin/Builder roles hold it).

## Storage caveat (multi-node)

The `data` PVC (Parquet landing, uploads, exports, backups) is mounted by the backend
**and** the worker. On multi-node clusters set `dataVolume.accessMode=ReadWriteMany` with an
RWX storage class (NFS, Longhorn, CephFS). With the default RWO the chart co-schedules
backend and worker on one node as a best effort — fine for k3s, wrong for real clusters.

## Ops

- CronJobs: `upm maintain` (landing prune + compaction), `upm backup --keep N`
  (engine-agnostic portable backup: Parquet-per-table + schema.sql), `pg_dump` of the
  control plane. All write to the shared `/data` volume.
- Metrics: backend pods carry `prometheus.io/*` scrape annotations
  (`/api/metrics`); set `metrics.serviceMonitor.enabled=true` under prometheus-operator.
- Rate limiting is in-process/per-pod: effective limit = `UPM_RATE_LIMIT_* x replicas`.
- In-chart Postgres/ClickHouse are single-replica StatefulSets without replication or
  PITR — use managed/external endpoints (`postgresql.enabled=false` +
  `postgresql.externalUrl`, `clickhouse.externalHost`) for anything serious. The Altinity
  ClickHouse operator is the graduation path for a replicated cluster.
