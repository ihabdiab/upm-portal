# ADR-010 — Maps: MapLibre GL + deck.gl (Kepler.gl deferred)

**Status:** Implemented (Phase 3)

## Decision
MapLibre GL for production map widgets; Kepler.gl for ad-hoc exploration. Geospatial queries run
on the DuckDB `spatial` backend (site lat/long).

## Why
Open-source, on-prem-friendly, no cloud tiles required; DuckDB `spatial` keeps geo queries in the
same engine as the KPIs.

## Status note
**Implemented in Phase 3** (`feature/phase3-echarts-maps`): the `map` widget renders with
**MapLibre GL + deck.gl** (ScatterplotLayer / HeatmapLayer), `viz: { lat, lon, weight, colorBy,
layer, tooltip[] }`. Basemap is configurable via `UPM_BASEMAP_STYLE_URL` with an offline
dark-canvas fallback (points render with zero tiles — air-gapped friendly). Chosen over embedding
Kepler.gl directly because Kepler is mapbox-gl-based (no native MapLibre), Redux-heavy, and awkward
air-gapped. **Kepler.gl is deferred as an optional "power exploration" mode**; the in-app `Explore`
page (DuckDB → map → save geo-join transform job + map dashboard) delivers the same capability now.
