# Milestone 0002 — Phase 3: ECharts chart engine + MapLibre/deck.gl geospatial Explore

**Status:** ✅ Delivered on `feature/phase3-echarts-maps` (off `main` @ `411e123`) — pending review/merge
**Verified:** 27 tests pass · ruff clean · frontend builds (app shell 127 kB; ECharts/maps lazy chunks) ·
geo round-trip exercised end-to-end (CSV → join SQL → `duckdb_query` job → geo table w/ lat/lon → map dashboard).

## Goal
Two capability upgrades requested after reviewing the running build:
1. **Charts** — adopt **Apache ECharts** as the single chart engine with a *rich* set of plot types
   (not just the basics).
2. **Geospatial exploration** — let analysts pull **DuckDB table data onto a map**, explore, decide,
   then **build & automate the same flow** (a repeatable job + a saved dashboard widget).

## Decisions (confirmed with the user)
- ECharts: **rich curated set** — line, bar (grouped/stacked), area, pie/donut, scatter, heatmap,
  gauge, radar, funnel, boxplot, treemap, sunburst. Replaces Recharts (widget defs are
  library-agnostic, so existing dashboards keep working).
- Map engine: **MapLibre + deck.gl** in-app now (token-free, offline-friendly, no Redux).
  **Architected so real Kepler.gl can be added later** as a "power mode" — kept as an explicit seam.
- Round-trip: **full** — explore → save as map widget **and** generate the geo-join transform job
  (auto data prep), reusing the existing `duckdb_query` job + dashboard PUT (no new backend machinery).
- Basemap: **configurable** via `UPM_BASEMAP_STYLE_URL`, with a **dark-canvas offline fallback** so
  KPI points render even with zero tiles; optional self-hosted TileServerGL for air-gapped sites.

## Scope (what this milestone delivers)
- ECharts engine in `WidgetRenderer.tsx` + per-type option builders; expanded `WidgetType` enum;
  Dashboard Builder controls for the new types.
- `MapWidget` (MapLibre + deck.gl: scatter / heatmap layers, color/size by KPI, hover tooltips).
- **Explore** workspace (`/explore`): pick a KPI table (+ optional `sites` geo join), map it live,
  then **Save** → creates a `duckdb_query` transform job (materializes the geo table, scheduled) and
  adds a map widget to a dashboard.
- Configurable basemap (`/api/ui-config` + Settings); higher-cap DuckDB preview for map exploration.
- Bundle hygiene: Vite manualChunks + lazy-load Explore/Map/ECharts.

## Reuse (not rebuilt)
`duckdb_query` transform jobs (the "automate" half) · dashboard PUT (persist widget) · `/query` &
`/duckdb/preview` (rows) · `effectiveViz`/`pivot`/`sanitizeQuery`, ⓘ inspector, freshness dot,
`SERIES_COLORS` palette.

## Deferred
Real Kepler.gl embed (seam preserved) · exotic charts (sankey/graph/candlestick) · raster-tile
bundling beyond the documented TileServerGL option.

## Verification (target)
`npm run build` (chunked) · `uv run pytest` (existing 23 + new: each WidgetType validates,
preview `limit` clamp, Explore round-trip job) · `uv run ruff check .` · live smoke: build a
gauge/heatmap/radar widget; Explore-join `cs_cell`↔`sites` → Save → confirm a new transform job +
a rendered map widget; toggle basemap URL vs offline fallback.
