import { useEffect, useMemo, useState } from "react";
import { Box, Typography } from "@mui/material";
import Map, { NavigationControl, useControl } from "react-map-gl/maplibre";
import { MapboxOverlay } from "@deck.gl/mapbox";
import { ScatterplotLayer } from "@deck.gl/layers";
import { HeatmapLayer } from "@deck.gl/aggregation-layers";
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

  const weightKey = viz.weight || viz.colorBy;
  const weights = weightKey ? points.map((p) => num(p[weightKey])).filter(Number.isFinite) : [];
  const wMin = weights.length ? Math.min(...weights) : 0;
  const wMax = weights.length ? Math.max(...weights) : 1;
  const norm = (v: number) => (wMax > wMin ? (v - wMin) / (wMax - wMin) : 0.5);

  const layers =
    viz.layer === "heatmap"
      ? [
          new HeatmapLayer({
            id: `${widget.id}-heat`,
            data: points,
            getPosition: (d: any) => [d._lon, d._lat],
            getWeight: (d: any) => (weightKey ? num(d[weightKey]) || 0 : 1),
            radiusPixels: 40,
          }),
        ]
      : [
          new ScatterplotLayer({
            id: `${widget.id}-pts`,
            data: points,
            getPosition: (d: any) => [d._lon, d._lat],
            getFillColor: (d: any) =>
              weightKey ? [...ramp(norm(num(d[weightKey]))), 200] : [67, 85, 185, 200],
            getRadius: (d: any) => (weightKey ? 6 + norm(num(d[weightKey])) * 18 : 8),
            radiusUnits: "pixels",
            pickable: true,
            stroked: true,
            getLineColor: [255, 255, 255, 120],
            lineWidthMinPixels: 0.5,
          }),
        ];

  const tooltipCols: string[] = viz.tooltip || [latKey, lonKey, weightKey].filter(Boolean);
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
