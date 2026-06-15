# ADR-012 — Chart engine: Apache ECharts

**Status:** Implemented (Phase 3)

## Decision
Apache **ECharts** (via `echarts-for-react`) is the single chart engine, replacing Recharts.
Widget definitions stay engine-agnostic JSON (`type` + `viz`), so all rendering is isolated in one
component (`apps/frontend/src/components/WidgetRenderer.tsx` + `charts/echartsOption.ts`).

## Why
Recharts covered only the basics. ECharts ships a far richer, well-maintained set of plot types with
better interactivity (legend scroll, tooltips, large-dataset canvas rendering). Because the dashboard
schema never encoded a library, the swap touched one renderer; existing dashboards kept working.

## Plot types wired
line, bar (grouped/stacked), area, pie/donut, scatter, heatmap, gauge, radar, funnel, boxplot,
treemap, sunburst. KPI and table remain bespoke MUI renderers; `map` is MapLibre + deck.gl (ADR-010).

## Trade-off
ECharts is ~1 MB; it is isolated into its own cacheable chunk (Vite `manualChunks`) and the app shell
stays ~127 kB. Exotic types (sankey, graph, candlestick, themeRiver) are deferred until needed.

## Revisit trigger
If pixel-exact custom visuals or D3-level bespoke charts are required, a per-widget custom renderer
can be added behind the same `type`/`viz` contract without disturbing others.
