# Milestone 0003 — Visualization, Wrangling & On-Prem AI

**Status:** ✅ Shipped on `main` · tagged **`v0.3.0-phase3-viz-ai`**
**Commits:** `18fdb35` (maps) · `d340cae` (hexbin/grid) · `3f462fe` (Wrangler) · `b7c8dd3` (AI) · `e0971e4` (Ollama docs)
(on top of milestone 0002: ECharts engine + first MapLibre/deck.gl maps)

## Goal
Turn the platform from "dashboards over data" into a **data studio**: rich charts, real
geospatial analysis, interactive data wrangling, and a built-in AI analyst — all on-prem.

## What shipped
**Charts (ECharts).** 12 plot types (line/bar/area/pie/scatter/heatmap/gauge/radar/funnel/
boxplot/treemap/sunburst) + KPI/table, auto-mapped from the query, with a per-widget query/SQL
inspector. App shell stays ~127 kB (echarts/maps are lazy chunks).

**Maps (MapLibre + deck.gl).** `map` widget + an **Explore** workspace: join a KPI table to a geo
table (e.g. `cs_cell` ↔ `sites` on SITE/SITE_ID), preview points/heatmap/hexbin/grid on a live map,
then **Save** → a `duckdb_query` transform job (materialized geo table) **and** a map dashboard.
Configurable basemap via `UPM_BASEMAP_STYLE_URL` with an offline **PMTiles** path + dark-canvas
fallback (air-gapped friendly). Real `sites.csv` (latin-1, 12,076 sites) ingested; 30 CS sites map.

**Wrangler.** A Data-Wrangler-style **Wrangle** tab: stack operations (filter/sort/keep/drop/
derive/rename/cast/fill/drop-missing/dedupe/limit) that compile to DuckDB SQL, with a live grid,
per-column profiles + click-through distributions, the generated SQL shown, and **Save as a
repeatable transform job**.

**AI assistant (on-prem).** Provider-agnostic agent (Anthropic Claude · OpenAI-compatible Qwen ·
**local Ollama**, verified live with `gemma4:e4b` tool-calling). Guarded tools: list/describe tables,
`run_readonly_sql` (SELECT-only, allow-listed, capped), `propose_chart`, and capability-gated
`create_transform_job` / `create_dashboard`. Floating ✨ dock on every page + a dedicated Assistant
tab. Never touches the write path or Oracle.

## Verified
35 automated tests (sql-tools, gateway, API smoke, Phase-2 ingest, Phase-3 widgets/maps/explore,
Wrangler profile/transform, AI agent loop via a mock provider) · ruff clean · frontend builds ·
**live** AI smoke against local Ollama (agent wrote + ran correct SQL and answered).

## Also fixed along the way
CSV encoding auto-detect (latin-1/utf-16); accidental 1.4 GB git blob cleaned (`.git` 580 MB → 3 MB);
local-run `.env` footgun; resilient query cache.

## Next
Explore power-mode (multi-layer, color/size-by, 3D, filters); AI streaming + apply-proposed-chart +
in-app key management; retention/compaction; then the ClickHouse decision with real row counts.
