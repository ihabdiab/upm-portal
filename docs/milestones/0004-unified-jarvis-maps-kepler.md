# Milestone 0004 — Unified: Explore Studio + Jarvis assistant + Kepler

**Status:** ✅ Merged to `main` · tagged **`v0.4.0`**
**Merges:** `feature/explore-studio` · `feature/assistant-jarvis` · `feature/kepler-embed`
(on top of 0003 `v0.3.0`)

## What this milestone brings together
Three parallel tracks merged into one `main`:

**Explore Studio (geospatial).** Multi-layer maps (`viz.layers[]`): per-layer type
(points/heatmap/hexbin/grid), color-by + size-by, opacity, cell size, and **3D extrusion**
(elevation by metric, tilts the camera) with a color legend. A full studio in the Explore page
(layer panel: add/remove/show-hide, sliders) and a 3D traffic-hexbin + points geo-demo dashboard.

**Jarvis assistant.** Persistent **memory** — conversations survive close/reopen (dock ↔ tab
shared), plus long-term memory the assistant recalls about you (a `remember` tool + system-prompt
injection). **Voice**: in-browser (Web Speech) and offline (local OpenAI-compatible STT/TTS proxy,
e.g. `speaches` = faster-whisper + Piper). **Real token streaming** (SSE) — answers type out live;
verified against local Ollama `gemma4:e4b`.

**Kepler.gl twin window.** A "Kepler" tab that embeds a locally-run kepler.gl container
(`krishnakhadka/keplergl`) in an iframe (it sends no X-Frame-Options/CSP). Explore-only for now;
`UPM_KEPLER_URL` configurable; a `kepler` service added to compose.

## Verified
38 automated tests green · ruff clean · unified frontend builds (2463 modules) · migration 0003
applies. The merge had a single conflict (ui-config keys), resolved by union.

## Branch hygiene
Merged branches deleted; `main` is the single source of truth at `v0.4.0`.

## Next (the road to a production-ready cut)
1. **Ops/Phase-4:** Prometheus `/metrics` + System Health page (stale-table gauge, run history,
   queue/cache), retention/compaction jobs, `EXPORT DATABASE` backups + recovery runbook, alerting.
2. **Proactive AI:** time-series from DATE_ID+HOUR_ID, anomaly detection, proactive briefings + wake word.
3. **Dashboard UX:** drag-and-drop layout, cascading filters, templates/clone.
4. **GraphRAG knowledge layer** (sites↔cells↔incidents↔docs; optional Obsidian source).
Then: a production-ready milestone candidate.
