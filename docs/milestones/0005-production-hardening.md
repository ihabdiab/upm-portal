# Milestone 0005 — Production hardening (the road to a production-ready cut)

**Status:** ✅ Shipped on `main` · tag **`v0.5.0`** (builds on 0004 `v0.4.0`)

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

## Part 2 — Proactive AI ✅
**Goal:** the assistant stops waiting to be asked — it computes real outliers and surfaces what
needs attention.

- **Anomaly engine** (`insights.py`): robust z-score (median + MAD, mean/std fallback) over a
  metric aggregated by a categorical dimension — resistant to the very outliers it hunts. Works on
  the snapshot CS data ("which regions/cells are abnormal") and any breakdown.
- **Operational briefing** (`briefing()`): scans visible tables and assembles stale-table warnings,
  recent job failures (24h), and the biggest cross-sectional anomaly per table (metric + dimension
  auto-detected by type + name hints). Deterministic text (`lines`/`headline`) so it's useful even
  with no LLM configured.
- **API** (`/api/insights/anomalies`, `/api/insights/briefing`, cap `project:view`) and **agent
  tools** (`detect_anomalies`, `get_briefing`) so the assistant answers "anything wrong?" /
  "which regions are anomalous?" with real computation, not hallucination.
- **Proactive UX**: the assistant shows a once-per-day **briefing card** on open (the "good
  morning" moment) with a one-tap "Discuss" that hands the briefing to the LLM to explain; anomaly
  + briefing tool results render as cards in chat. System Health shows the same insights inline.

*Verified:* `test_api_insights.py` — robust scoring (outlier vs constant), `detect_anomalies` over
a stub gateway (deterministic outlier), and the endpoints over demo data (structure, 404, briefing
lines); ruff clean; frontend builds.

## Part 3 — Dashboard UX: drag-and-drop layout ✅
**Goal:** the builder feels like a product, not a coordinate form.

- A shared **`DashboardGrid`** (react-grid-layout, 12-col) used by both the viewer (static) and
  the builder (drag/resize). Dragging is constrained to a tile header handle so widget contents
  stay interactive; resizing is corner-grab.
- The builder gains a **WYSIWYG "Arrange layout" canvas** rendering live widget tiles you drag and
  resize; positions write straight back to each widget's `{x,y,w,h}` and save with the dashboard.
  The old per-widget numeric x/y/w/h form is replaced by a position summary + the canvas.
- The viewer renders through the same grid (pixel parity with the builder) and gains an **Edit**
  shortcut for authors.

*Verified:* frontend builds (react-grid-layout integrated, 2491 modules); no backend/schema change
(widget `grid` model unchanged), existing dashboard tests still green.

Deferred to a later pass: cascading global filters, templates/clone.

## Part 4 — GraphRAG knowledge layer ✅
**Goal:** connect the dots — sites ↔ cells ↔ areas ↔ incidents ↔ docs — and let the assistant
reason over relationships, fully offline.

- **Graph builder** (`kg.py`): constructs a small, meaningful graph from what the platform already
  knows — entities (sites/cells) and the **areas** (region/governorate) they sit in (column roles
  auto-detected), **incidents derived from the anomaly engine** (so the graph reflects what's
  actually wrong), and optional **Markdown/Obsidian docs** with `[[wikilinks]]` + entity-mention
  edges. Persisted to control-plane tables `kg_nodes` / `kg_edges` (migration 0004).
- **Retrieval** (offline, no embeddings/services): keyword `search`, neighborhood `ego` (BFS to N
  hops), capped `subgraph` for viz, `stats`.
- **API** `/api/graph/{build,stats,search,subgraph,node/{id}/ego}` (read = `project:view`, build =
  `job:author`) + agent tools `graph_search` / `graph_neighbors` so the assistant can answer
  "what's affected in <area>?" / "what do we know about <site>?" by traversing the graph.
- **Knowledge page** (`/knowledge`): a force-directed ECharts graph (reuses the existing echarts
  bundle — no new dep) with search, click-to-expand neighborhoods, node detail, and a rebuild
  button. **`upm kg-build [--docs <vault>]`** builds/refreshes it (incl. from an Obsidian vault).

*Verified:* `test_api_graph.py` — build + stats/subgraph/ego, search, Markdown wikilink ingestion,
author-only build guard; migration 0004 applies (kg_nodes/kg_edges); frontend builds; live CLI
smoke (`upm demo` → `upm kg-build --docs vault` → 18 nodes / 15 edges, docs ingested).

## Then
With ops, proactive AI, dashboard UX, and the knowledge layer in place, `main` is the
**production-ready candidate** — ready to tag once reviewed.
