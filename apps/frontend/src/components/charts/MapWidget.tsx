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

  const initialViewState = useMemo(() => {
    if (!points.length) return { longitude: 30, latitude: 27, zoom: 4 };
    const lats = points.map((p) => p._lat);
    const lons = points.map((p) => p._lon);
    return {
      longitude: (Math.min(...lons) + Math.max(...lons)) / 2,
      latitude: (Math.min(...lats) + Math.max(...lats)) / 2,
      zoom: 5.2,
    };
  }, [points]);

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

  // Color encodes viz.colorBy (falls back to viz.weight); size encodes viz.sizeBy.
  const colorKey = viz.colorBy || viz.weight;
  const sizeKey = viz.sizeBy || viz.weight;
  const span = (key?: string) => {
    const vals = key ? points.map((p) => num(p[key])).filter(Number.isFinite) : [];
    const lo = vals.length ? Math.min(...vals) : 0;
    const hi = vals.length ? Math.max(...vals) : 1;
    return (v: number) => (hi > lo ? (v - lo) / (hi - lo) : 0.5);
  };
  const cNorm = span(colorKey);
  const sNorm = span(sizeKey);
  const radiusM = Number(viz.radius) || 6000; // meters, for hexbin/grid cells
  // Sequential blue color range for aggregation layers (Kepler-style).
  const COLOR_RANGE: any = [
    [239, 243, 255], [189, 215, 231], [107, 174, 214], [49, 130, 189], [8, 81, 156], [8, 48, 107],
  ];
  const aggProps: any = {
    id: `${widget.id}-agg`,
    data: points,
    getPosition: (d: any) => [d._lon, d._lat],
    getColorWeight: (d: any) => (colorKey ? num(d[colorKey]) || 0 : 1),
    colorAggregation: "SUM",
    colorRange: COLOR_RANGE,
    extruded: false,
    pickable: true,
    opacity: 0.82,
  };

  let layers: any[];
  if (viz.layer === "heatmap") {
    layers = [new HeatmapLayer({
      id: `${widget.id}-heat`, data: points,
      getPosition: (d: any) => [d._lon, d._lat],
      getWeight: (d: any) => (colorKey ? num(d[colorKey]) || 0 : 1),
      radiusPixels: 40,
    })];
  } else if (viz.layer === "hexbin") {
    layers = [new HexagonLayer({ ...aggProps, radius: radiusM })];
  } else if (viz.layer === "grid") {
    layers = [new GridLayer({ ...aggProps, cellSize: radiusM })];
  } else {
    layers = [new ScatterplotLayer({
      id: `${widget.id}-pts`, data: points,
      getPosition: (d: any) => [d._lon, d._lat],
      getFillColor: (d: any) => (colorKey ? [...ramp(cNorm(num(d[colorKey]))), 210] : [67, 85, 185, 210]),
      getRadius: (d: any) => (sizeKey ? 6 + sNorm(num(d[sizeKey])) * 18 : 8),
      radiusUnits: "pixels",
      pickable: true,
      stroked: true,
      getLineColor: [255, 255, 255, 120],
      lineWidthMinPixels: 0.5,
    })];
  }

  const tooltipCols: string[] = viz.tooltip || [latKey, lonKey, colorKey].filter(Boolean);
  const getTooltip = ({ object }: any) =>
    object && {
      html: tooltipCols
        .map((c) => `<div><b>${c}</b>: ${object[c]}</div>`)
        .join(""),
      style: { background: "#111", color: "#fff", fontSize: "12px", borderRadius: "6px" },
    };

  return (
    <Box sx={{ height, position: "relative", borderRadius: 1, overflow: "hidden" }}>
      <Map initialViewState={initialViewState} mapStyle={style} style={{ width: "100%", height }}>
        <DeckOverlay layers={layers} getTooltip={getTooltip} interleaved={false} />
        <NavigationControl position="top-right" showCompass={false} />
      </Map>
    </Box>
  );
}
