import { useEffect, useMemo, useState } from "react";
import { Box, Typography } from "@mui/material";
import Map, { NavigationControl, useControl } from "react-map-gl/maplibre";
import { MapboxOverlay } from "@deck.gl/mapbox";
import { ScatterplotLayer } from "@deck.gl/layers";
import { GridLayer, HeatmapLayer, HexagonLayer } from "@deck.gl/aggregation-layers";
import maplibregl from "maplibre-gl";
import { Protocol } from "pmtiles";
import "maplibre-gl/dist/maplibre-gl.css";
import type { Widget } from "../../api/types";
import { getUiConfig } from "../../api/uiConfig";

// Offline fallback: a valid MapLibre style that draws only a dark background — no tiles,
// no network. deck.gl points render on top, so a map always works even air-gapped.
const EMPTY_DARK_STYLE: any = {
  version: 8,
  sources: {},
  layers: [{ id: "bg", type: "background", paint: { "background-color": "#0b1020" } }],
};

// Register the pmtiles:// protocol once so a single-file PMTiles basemap (offline-friendly)
// works without a tile server. Safe to call repeatedly.
let _pmtilesReady = false;
function ensurePmtiles() {
  if (_pmtilesReady) return;
  try {
    maplibregl.addProtocol("pmtiles", new Protocol().tile);
    _pmtilesReady = true;
  } catch {
    /* already registered */
  }
}

/**
 * Resolve the configured basemap into a MapLibre style:
 *  - empty               -> dark canvas (offline, points still render)
 *  - *.pmtiles URL       -> a Protomaps vector basemap from that single file (offline-capable)
 *  - any other URL       -> used directly as a style.json
 */
async function resolveStyle(url: string | null): Promise<any> {
  if (!url) return EMPTY_DARK_STYLE;
  if (url.endsWith(".pmtiles")) {
    ensurePmtiles();
    try {
      const themes: any = await import("protomaps-themes-base");
      const layersFn = themes.layers || themes.default;
      return {
        version: 8,
        glyphs: "https://protomaps.github.io/basemaps-assets/fonts/{fontstack}/{range}.pbf",
        sources: {
          protomaps: { type: "vector", url: `pmtiles://${url}`, attribution: "© OpenStreetMap" },
        },
        layers: layersFn("protomaps", "light"),
      };
    } catch {
      return EMPTY_DARK_STYLE; // themes/pmtiles failed -> never break the map
    }
  }
  return url;
}

const num = (v: any) => (typeof v === "number" ? v : Number(v));

function pickKey(rows: any[], preferred: string | undefined, candidates: string[]): string | undefined {
  if (preferred) return preferred;
  if (!rows.length) return undefined;
  const keys = Object.keys(rows[0]);
  return keys.find((k) => candidates.includes(k.toLowerCase()));
}

function ramp(t: number): [number, number, number] {
  const a = [230, 236, 255];
  const b = [26, 35, 126];
  const u = Math.max(0, Math.min(1, t));
  return [0, 1, 2].map((i) => Math.round(a[i] + (b[i] - a[i]) * u)) as [number, number, number];
}

function DeckOverlay(props: any) {
  const overlay = useControl(() => new MapboxOverlay(props));
  overlay.setProps(props);
  return null;
}

export default function MapWidget({
  widget, rows, height, viz,
}: { widget: Widget; rows: any[]; height: number; viz: Record<string, any> }) {
  const [style, setStyle] = useState<any>(EMPTY_DARK_STYLE);

  useEffect(() => {
    let active = true;
    getUiConfig()
      .then((c) => resolveStyle(c.basemap_style_url))
      .then((s) => active && setStyle(s));
    return () => {
      active = false;
    };
  }, []);

  const latKey = pickKey(rows, viz.lat, ["latitude", "lat", "y"]);
  const lonKey = pickKey(rows, viz.lon, ["longitude", "long", "lon", "lng", "x"]);

  const points = useMemo(() => {
    if (!latKey || !lonKey) return [];
    return rows
      .map((r) => ({ ...r, _lat: num(r[latKey]), _lon: num(r[lonKey]) }))
      .filter((r) => Number.isFinite(r._lat) && Number.isFinite(r._lon));
  }, [rows, latKey, lonKey]);

  // One or many layers: viz.layers[] (Explore studio) or the single legacy viz (dashboards).
  const layerCfgs: any[] = Array.isArray(viz.layers) && viz.layers.length ? viz.layers : [viz];
  const anyExtruded = layerCfgs.some((c) => c.extruded && (c.layer === "hexbin" || c.layer === "grid"));

  const initialViewState = useMemo(() => {
    const base = { longitude: 30, latitude: 27, zoom: 4,
      pitch: anyExtruded ? 48 : 0, bearing: anyExtruded ? -18 : 0 };
    if (!points.length) return base;
    const lats = points.map((p) => p._lat);
    const lons = points.map((p) => p._lon);
    return { ...base,
      longitude: (Math.min(...lons) + Math.max(...lons)) / 2,
      latitude: (Math.min(...lats) + Math.max(...lats)) / 2,
      zoom: 5.4 };
  }, [points, anyExtruded]);

  if (!latKey || !lonKey) {
    return (
      <Box sx={{ display: "grid", placeItems: "center", height }}>
        <Typography variant="body2" color="text.secondary" sx={{ textAlign: "center", px: 2 }}>
          No latitude/longitude columns found. Set <b>viz.lat</b> / <b>viz.lon</b> (or include
          LATITUDE/LONGITUDE columns) — build it in Explore.
        </Typography>
      </Box>
    );
  }

  // Sequential blue color range for aggregation layers (Kepler-style).
  const COLOR_RANGE: any = [
    [239, 243, 255], [189, 215, 231], [107, 174, 214], [49, 130, 189], [8, 81, 156], [8, 48, 107],
  ];
  const span = (key?: string) => {
    const vals = key ? points.map((p) => num(p[key])).filter(Number.isFinite) : [];
    const lo = vals.length ? Math.min(...vals) : 0;
    const hi = vals.length ? Math.max(...vals) : 1;
    return (v: number) => (hi > lo ? (v - lo) / (hi - lo) : 0.5);
  };

  function makeLayer(cfg: any, idx: number) {
    const type = cfg.layer || cfg.type || "points";
    const colorKey = cfg.colorBy || cfg.weight;
    const sizeKey = cfg.sizeBy || cfg.weight;
    const elevKey = cfg.elevationBy || colorKey;
    const opacity = cfg.opacity ?? 0.85;
    const radiusM = Number(cfg.radius) || 6000;
    const cNorm = span(colorKey);
    const sNorm = span(sizeKey);
    const id = `${widget.id}-l${idx}`;
    const alpha = Math.round(opacity * 255);

    if (type === "heatmap") {
      return new HeatmapLayer({
        id, data: points, getPosition: (d: any) => [d._lon, d._lat],
        getWeight: (d: any) => (colorKey ? num(d[colorKey]) || 0 : 1), radiusPixels: 44, opacity,
      });
    }
    if (type === "hexbin" || type === "grid") {
      const common: any = {
        id, data: points, getPosition: (d: any) => [d._lon, d._lat],
        getColorWeight: (d: any) => (colorKey ? num(d[colorKey]) || 0 : 1),
        getElevationWeight: (d: any) => (elevKey ? num(d[elevKey]) || 0 : 1),
        colorAggregation: "SUM", elevationAggregation: "SUM", colorRange: COLOR_RANGE,
        extruded: !!cfg.extruded, elevationScale: Number(cfg.elevationScale) || 25,
        pickable: true, opacity,
      };
      return type === "hexbin"
        ? new HexagonLayer({ ...common, radius: radiusM })
        : new GridLayer({ ...common, cellSize: radiusM });
    }
    return new ScatterplotLayer({
      id, data: points, getPosition: (d: any) => [d._lon, d._lat],
      getFillColor: (d: any) => (colorKey ? [...ramp(cNorm(num(d[colorKey]))), alpha] : [67, 85, 185, alpha]),
      getRadius: (d: any) => (sizeKey ? 6 + sNorm(num(d[sizeKey])) * 22 : 8),
      radiusUnits: "pixels", pickable: true, stroked: true,
      getLineColor: [255, 255, 255, 140], lineWidthMinPixels: 0.5,
    });
  }

  const layers = layerCfgs.filter((c) => c.visible !== false).map(makeLayer);

  // Legend from the first visible layer that encodes a color metric.
  const legendCfg = layerCfgs.find((c) => c.visible !== false && (c.colorBy || c.weight));
  const legendKey: string | undefined = legendCfg ? (legendCfg.colorBy || legendCfg.weight) : undefined;
  const lvals = legendKey ? points.map((p) => num(p[legendKey])).filter(Number.isFinite) : [];
  const lLo = lvals.length ? Math.min(...lvals) : null;
  const lHi = lvals.length ? Math.max(...lvals) : null;
  const fmt = (v: number) => Math.abs(v) >= 1000 ? v.toLocaleString(undefined, { maximumFractionDigits: 0 }) : v.toLocaleString(undefined, { maximumFractionDigits: 2 });

  const tooltipCols: string[] = viz.tooltip || [latKey, lonKey, legendKey].filter(Boolean) as string[];
  const getTooltip = ({ object }: any) =>
    object && {
      html: tooltipCols.map((c) => `<div><b>${c}</b>: ${object[c] ?? object.points?.length ?? ""}</div>`).join(""),
      style: { background: "#111", color: "#fff", fontSize: "12px", borderRadius: "6px", padding: "6px 8px" },
    };

  return (
    <Box sx={{ height, position: "relative", borderRadius: 1, overflow: "hidden" }}>
      <Map initialViewState={initialViewState} mapStyle={style} style={{ width: "100%", height }}>
        <DeckOverlay layers={layers} getTooltip={getTooltip} interleaved={false} />
        <NavigationControl position="top-right" visualizePitch showCompass />
      </Map>
      {legendKey && lLo != null && lHi != null && (
        <Box sx={{ position: "absolute", left: 12, bottom: 12, bgcolor: "rgba(255,255,255,0.93)",
          borderRadius: 1, px: 1.25, py: 0.75, boxShadow: 2 }}>
          <Typography sx={{ fontSize: 11, fontWeight: 700, mb: 0.25 }}>{legendKey}</Typography>
          <Box sx={{ height: 10, width: 150, borderRadius: 0.5,
            background: "linear-gradient(to right, rgb(239,243,255), rgb(8,48,107))" }} />
          <Box sx={{ display: "flex", justifyContent: "space-between", fontSize: 10.5, color: "text.secondary" }}>
            <span>{fmt(lLo)}</span><span>{fmt(lHi)}</span>
          </Box>
        </Box>
      )}
    </Box>
  );
}
