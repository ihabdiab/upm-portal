# Milestones

A running log of what has shipped and what is planned, in plain terms. Each milestone file
records the goal, what was delivered (or planned), the commits, and how it was verified — so the
project's progress is legible without reading git history.

| # | Milestone | Status |
|---|-----------|--------|
| [0001](0001-foundation-phase1-2.md) | Foundation — v1 MVP + Phase 2 (builders, multi-source ingestion, real data) | ✅ Shipped on `main` |
| [0002](0002-phase3-echarts-maps.md) | Phase 3 — ECharts chart engine + MapLibre/deck.gl geospatial Explore | ✅ Merged to `main` |
| [0003](0003-viz-wrangle-ai.md) | Visualization + Wrangler + on-prem AI assistant | ✅ Shipped on `main` · tag `v0.3.0-phase3-viz-ai` |
| [0004](0004-unified-jarvis-maps-kepler.md) | Unified: Explore Studio (3D) + Jarvis (memory/voice/streaming) + Kepler | ✅ Merged to `main` · tag `v0.4.0` |
| [0005](0005-production-hardening.md) | Production hardening — ops/observability, proactive AI, dashboard UX, GraphRAG | ✅ Shipped on `main` · tag `v0.5.0` |

Branch policy: feature work happens on a branch (e.g. `feature/phase3-echarts-maps`); `main` holds
reviewed, merged milestones.
