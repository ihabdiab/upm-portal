import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  Divider,
  FormControlLabel,
  IconButton,
  MenuItem,
  Slider,
  Stack,
  Switch,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
  Typography,
} from "@mui/material";
import ExploreIcon from "@mui/icons-material/Explore";
import LayersIcon from "@mui/icons-material/Layers";
import AddIcon from "@mui/icons-material/Add";
import DeleteIcon from "@mui/icons-material/Delete";
import VisibilityIcon from "@mui/icons-material/Visibility";
import VisibilityOffIcon from "@mui/icons-material/VisibilityOff";
import { api } from "../api/client";
import type { ProjectOut, TableSummary } from "../api/types";
import MapWidget from "../components/charts/MapWidget";

const AGG_FNS = ["sum", "avg", "max", "min", "count"];
const LAYER_TYPES = ["points", "heatmap", "hexbin", "grid"];
const q = (id: string) => `"${id}"`;
const alias = (s: string) => (s || "metric").toLowerCase().replace(/[^a-z0-9_]/g, "_");

interface MapLayer {
  id: string;
  type: string;
  colorBy: string;
  sizeBy: string;
  radiusKm: number;
  opacity: number;
  extruded: boolean;
  elevationScale: number;
  visible: boolean;
}

let _lid = 0;
function newLayer(type = "points"): MapLayer {
  return { id: `L${++_lid}`, type, colorBy: "", sizeBy: "", radiusKm: 6, opacity: 0.85,
    extruded: type === "hexbin", elevationScale: 25, visible: true };
}

/**
 * Geospatial Explore (Phase 3). Analysts map DuckDB data, then SAVE — which (for a join)
 * creates a `duckdb_query` transform job that materializes the geo table AND adds a map
 * widget to a dashboard. Exploration -> decision -> automated, repeatable flow.
 */
export default function ExplorePage() {
  const nav = useNavigate();
  const [tables, setTables] = useState<string[]>([]);
  const [colsByTable, setColsByTable] = useState<Record<string, string[]>>({});
  const [projects, setProjects] = useState<ProjectOut[]>([]);

  const [mode, setMode] = useState<"join" | "coords">("join");
  const [baseTable, setBaseTable] = useState("");
  const [geoTable, setGeoTable] = useState("");
  const [baseJoinCol, setBaseJoinCol] = useState("");
  const [geoJoinCol, setGeoJoinCol] = useState("");
  const [latCol, setLatCol] = useState("");
  const [lonCol, setLonCol] = useState("");
  const [metricCol, setMetricCol] = useState("");
  const [aggFn, setAggFn] = useState("sum");
  const [layers, setLayers] = useState<MapLayer[]>([newLayer("points")]);

  const [rows, setRows] = useState<any[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ sev: "info" | "error" | "success"; text: string } | null>(null);

  // save targets
  const [targetTable, setTargetTable] = useState("");
  const [projectId, setProjectId] = useState<number | "">("");
  const [dashName, setDashName] = useState("Geospatial");

  useEffect(() => {
    api.get<TableSummary[]>("/catalog/tables").then(({ data }) => setTables(data.map((t) => t.table_name)));
    api.get<ProjectOut[]>("/projects").then(({ data }) => {
      setProjects(data);
      if (data[0]) setProjectId(data[0].id);
    });
  }, []);

  async function ensureCols(table: string) {
    if (!table || colsByTable[table]) return;
    const { data } = await api.get(`/catalog/tables/${table}`);
    setColsByTable((m) => ({ ...m, [table]: data.columns.map((c: any) => c.name) }));
  }

  const baseCols = colsByTable[baseTable] ?? [];
  const geoCols = colsByTable[geoTable] ?? [];
  const metricAlias = alias(metricCol);

  const sql = useMemo(() => {
    if (mode !== "join" || !baseTable || !geoTable || !baseJoinCol || !geoJoinCol || !latCol || !lonCol)
      return "";
    const metric = metricCol
      ? `, ${aggFn}(b.${q(metricCol)}) AS ${q(metricAlias)}`
      : ", count(*) AS n";
    return (
      `SELECT b.${q(baseJoinCol)} AS site, ` +
      `any_value(g.${q(latCol)}) AS lat, any_value(g.${q(lonCol)}) AS lon${metric} ` +
      `FROM ${q(baseTable)} b JOIN ${q(geoTable)} g ON b.${q(baseJoinCol)} = g.${q(geoJoinCol)} ` +
      `GROUP BY b.${q(baseJoinCol)}`
    );
  }, [mode, baseTable, geoTable, baseJoinCol, geoJoinCol, latCol, lonCol, metricCol, aggFn, metricAlias]);

  const defaultMetric = mode === "join" ? (metricCol ? metricAlias : "n") : (metricCol || "");
  const lat = mode === "join" ? "lat" : latCol;
  const lon = mode === "join" ? "lon" : lonCol;
  // Columns available to encode (after a preview we use the real result columns).
  const resultCols: string[] = rows && rows.length
    ? Object.keys(rows[0]).filter((k) => k !== lat && k !== lon)
    : (mode === "join" ? [defaultMetric].filter(Boolean) : baseCols.filter((c) => c !== lat && c !== lon));

  const previewViz = useMemo(() => ({
    lat, lon,
    tooltip: mode === "join" ? ["site", defaultMetric].filter(Boolean) : [lat, lon, defaultMetric].filter(Boolean),
    layers: layers.map((L) => ({
      layer: L.type,
      colorBy: L.colorBy || defaultMetric || undefined,
      sizeBy: L.sizeBy || L.colorBy || defaultMetric || undefined,
      elevationBy: L.colorBy || defaultMetric || undefined,
      radius: L.radiusKm * 1000,
      opacity: L.opacity,
      extruded: L.extruded,
      elevationScale: L.elevationScale,
      visible: L.visible,
    })),
  }), [lat, lon, mode, defaultMetric, layers]);

  // Make the preview map large: full width + most of the viewport height.
  const mapH = Math.max(600, Math.round((typeof window !== "undefined" ? window.innerHeight : 900) * 0.78));

  function setLayer(i: number, patch: Partial<MapLayer>) {
    setLayers((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  }

  async function preview() {
    setBusy(true);
    setMsg(null);
    setRows(null);
    try {
      if (mode === "join") {
        if (!sql) throw new Error("fill in the join fields first");
        const { data } = await api.post("/duckdb/preview", { sql, limit: 5000 });
        setRows(data.rows);
      } else {
        if (!baseTable || !latCol || !lonCol) throw new Error("pick table + lat/lon columns");
        const { data } = await api.post("/query", { table: baseTable, columns: [], limit: 5000 });
        setRows(data.rows);
      }
    } catch (e: any) {
      setMsg({ sev: "error", text: e?.response?.data?.detail || e.message || "preview failed" });
    } finally {
      setBusy(false);
    }
  }

  function mapWidget(table: string) {
    return {
      id: `map_${Math.random().toString(36).slice(2, 7)}`,
      type: "map",
      title: `${baseTable} — geospatial`,
      source: { table },
      query: { table, columns: [], limit: 5000 },
      viz: previewViz,
      grid: { x: 0, y: 0, w: 12, h: 8 },
    };
  }

  async function save() {
    setBusy(true);
    setMsg(null);
    try {
      let widgetTable = baseTable;

      // Join mode: materialize the geo table via a duckdb_query transform job, then run it.
      if (mode === "join") {
        if (!targetTable) throw new Error("name the target geo table");
        const jobName = `derive_${targetTable}`;
        const { data: job } = await api.post("/jobs", {
          name: jobName,
          source: { kind: "duckdb_query", duckdb_sql: sql },
          target_table: targetTable,
          schedule: { every: "1d" },
          load_mode: "full",
        });
        await api.post(`/jobs/${job.id}/run`);
        widgetTable = targetTable;
      }

      // Add a map widget to a (new) dashboard in the chosen project.
      if (projectId === "") throw new Error("pick a project");
      const { data: dash } = await api.post(`/projects/${projectId}/dashboards`, {
        name: dashName,
        definition: { version: 1, layout: { cols: 12, rowHeight: 40 }, widgets: [mapWidget(widgetTable)] },
      });
      setMsg({ sev: "success", text: `Saved. ${mode === "join" ? "Transform job created + run, and a" : "A"} map dashboard was created.` });
      setTimeout(() => nav(`/dashboards/${dash.id}`), 900);
    } catch (e: any) {
      setMsg({ sev: "error", text: e?.response?.data?.detail || e.message || "save failed" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Box>
      <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
        <ExploreIcon color="primary" />
        <Typography variant="h5">Explore (geospatial)</Typography>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Map DuckDB data, find what's worth tracking, then <b>Save</b> — for a join this creates a
        repeatable transform job (KPIs ↔ site coordinates) and a map dashboard. Explore → decide →
        automate.
      </Typography>
      {msg && <Alert severity={msg.sev} sx={{ mb: 2 }} onClose={() => setMsg(null)}>{msg.text}</Alert>}

      <Card variant="outlined" sx={{ mb: 2 }}>
        <CardContent>
          <ToggleButtonGroup
            size="small" exclusive value={mode}
            onChange={(_, v) => v && setMode(v)} sx={{ mb: 2 }}
          >
            <ToggleButton value="join">Join KPIs ↔ geo table</ToggleButton>
            <ToggleButton value="coords">Table already has lat/lon</ToggleButton>
          </ToggleButtonGroup>

          <Stack spacing={2}>
            <Stack direction="row" spacing={2} flexWrap="wrap" useFlexGap>
              <TextField select label="KPI / base table" value={baseTable} sx={{ minWidth: 200 }}
                onChange={(e) => { setBaseTable(e.target.value); ensureCols(e.target.value); }}>
                {tables.map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}
              </TextField>

              {mode === "join" && (
                <TextField select label="Geo table (lat/lon)" value={geoTable} sx={{ minWidth: 180 }}
                  onChange={(e) => { setGeoTable(e.target.value); ensureCols(e.target.value); }}>
                  {tables.map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}
                </TextField>
              )}
            </Stack>

            {mode === "join" ? (
              <Stack direction="row" spacing={2} flexWrap="wrap" useFlexGap>
                <TextField select label="Base join key" value={baseJoinCol} sx={{ minWidth: 150 }}
                  onChange={(e) => setBaseJoinCol(e.target.value)}>
                  {baseCols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
                </TextField>
                <TextField select label="Geo join key" value={geoJoinCol} sx={{ minWidth: 150 }}
                  onChange={(e) => setGeoJoinCol(e.target.value)}>
                  {geoCols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
                </TextField>
                <TextField select label="Lat (geo)" value={latCol} sx={{ minWidth: 130 }}
                  onChange={(e) => setLatCol(e.target.value)}>
                  {geoCols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
                </TextField>
                <TextField select label="Lon (geo)" value={lonCol} sx={{ minWidth: 130 }}
                  onChange={(e) => setLonCol(e.target.value)}>
                  {geoCols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
                </TextField>
                <TextField select label="Metric (base)" value={metricCol} sx={{ minWidth: 150 }}
                  onChange={(e) => setMetricCol(e.target.value)}>
                  <MenuItem value="">(count of rows)</MenuItem>
                  {baseCols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
                </TextField>
                <TextField select label="Agg" value={aggFn} sx={{ width: 100 }} disabled={!metricCol}
                  onChange={(e) => setAggFn(e.target.value)}>
                  {AGG_FNS.map((f) => <MenuItem key={f} value={f}>{f}</MenuItem>)}
                </TextField>
              </Stack>
            ) : (
              <Stack direction="row" spacing={2} flexWrap="wrap" useFlexGap>
                <TextField select label="Lat column" value={latCol} sx={{ minWidth: 140 }}
                  onChange={(e) => setLatCol(e.target.value)}>
                  {baseCols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
                </TextField>
                <TextField select label="Lon column" value={lonCol} sx={{ minWidth: 140 }}
                  onChange={(e) => setLonCol(e.target.value)}>
                  {baseCols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
                </TextField>
                <TextField select label="Color/size by" value={metricCol} sx={{ minWidth: 150 }}
                  onChange={(e) => setMetricCol(e.target.value)}>
                  <MenuItem value="">(none)</MenuItem>
                  {baseCols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
                </TextField>
              </Stack>
            )}

            <Box>
              <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
                <LayersIcon fontSize="small" color="action" />
                <Typography variant="subtitle2">Layers</Typography>
                <Box sx={{ flexGrow: 1 }} />
                <Button size="small" startIcon={<AddIcon />}
                  onClick={() => setLayers((ls) => [...ls, newLayer("hexbin")])}>Add layer</Button>
              </Stack>
              <Stack spacing={1}>
                {layers.map((L, i) => (
                  <LayerRow key={L.id} layer={L} cols={resultCols} canRemove={layers.length > 1}
                    onChange={(p) => setLayer(i, p)}
                    onRemove={() => setLayers((ls) => ls.filter((_, j) => j !== i))} />
                ))}
              </Stack>
            </Box>

            <Button variant="contained" onClick={preview} disabled={busy}>Preview on map</Button>

            {mode === "join" && sql && (
              <Box component="pre" sx={{ m: 0, p: 1.5, borderRadius: 2, bgcolor: "grey.900", color: "grey.100", fontSize: 12.5, overflow: "auto" }}>
                {sql}
              </Box>
            )}
          </Stack>
        </CardContent>
      </Card>

      {rows && (
        <Card variant="outlined" sx={{ mb: 2 }}>
          <CardContent>
            <Stack direction="row" spacing={1} sx={{ mb: 1 }} alignItems="center">
              <Typography variant="subtitle2">Map preview</Typography>
              <Chip size="small" label={`${rows.length} points`} />
            </Stack>
            <MapWidget
              widget={{ id: "explore", type: "map" } as any}
              rows={rows}
              viz={previewViz}
              height={mapH}
            />
          </CardContent>
        </Card>
      )}

      {rows && rows.length > 0 && (
        <Card variant="outlined">
          <CardContent>
            <Divider textAlign="left" sx={{ mb: 2 }}><Typography variant="caption">Save & automate</Typography></Divider>
            <Stack direction="row" spacing={2} flexWrap="wrap" useFlexGap alignItems="center">
              {mode === "join" && (
                <TextField label="Target geo table" value={targetTable}
                  onChange={(e) => setTargetTable(e.target.value)} placeholder={`${baseTable}_geo`} sx={{ width: 200 }} />
              )}
              <TextField select label="Project" value={projectId} sx={{ width: 200 }}
                onChange={(e) => setProjectId(Number(e.target.value))}>
                {projects.map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}
              </TextField>
              <TextField label="New dashboard name" value={dashName} onChange={(e) => setDashName(e.target.value)} sx={{ width: 220 }} />
              <Button variant="contained" onClick={save} disabled={busy || (mode === "join" && !targetTable)}>
                {mode === "join" ? "Create job + map dashboard" : "Create map dashboard"}
              </Button>
            </Stack>
          </CardContent>
        </Card>
      )}
    </Box>
  );
}

function LayerRow({
  layer: L, cols, onChange, onRemove, canRemove,
}: {
  layer: MapLayer; cols: string[]; canRemove: boolean;
  onChange: (p: Partial<MapLayer>) => void; onRemove: () => void;
}) {
  const agg = L.type === "hexbin" || L.type === "grid";
  return (
    <Box sx={{ p: 1, border: 1, borderColor: "divider", borderRadius: 1, opacity: L.visible ? 1 : 0.5 }}>
      <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap alignItems="center">
        <Tooltip title={L.visible ? "hide layer" : "show layer"}>
          <IconButton size="small" onClick={() => onChange({ visible: !L.visible })}>
            {L.visible ? <VisibilityIcon fontSize="small" /> : <VisibilityOffIcon fontSize="small" />}
          </IconButton>
        </Tooltip>
        <TextField select size="small" label="type" value={L.type} sx={{ width: 110 }}
          onChange={(e) => onChange({ type: e.target.value, extruded: e.target.value === "hexbin" ? L.extruded : false })}>
          {LAYER_TYPES.map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}
        </TextField>
        <TextField select size="small" label="color by" value={L.colorBy} sx={{ minWidth: 130 }}
          onChange={(e) => onChange({ colorBy: e.target.value })}>
          <MenuItem value="">(auto)</MenuItem>
          {cols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
        </TextField>
        {L.type === "points" && (
          <TextField select size="small" label="size by" value={L.sizeBy} sx={{ minWidth: 120 }}
            onChange={(e) => onChange({ sizeBy: e.target.value })}>
            <MenuItem value="">(uniform)</MenuItem>
            {cols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
          </TextField>
        )}
        {agg && (
          <TextField type="number" size="small" label="cell km" value={L.radiusKm} sx={{ width: 90 }}
            onChange={(e) => onChange({ radiusKm: Math.max(1, Number(e.target.value) || 1) })} />
        )}
        {agg && (
          <FormControlLabel sx={{ m: 0 }}
            control={<Switch size="small" checked={L.extruded} onChange={(e) => onChange({ extruded: e.target.checked })} />}
            label={<Typography variant="caption">3D</Typography>} />
        )}
        {agg && L.extruded && (
          <Box sx={{ width: 110 }}>
            <Typography variant="caption" color="text.secondary">height</Typography>
            <Slider size="small" min={5} max={200} value={L.elevationScale}
              onChange={(_, v) => onChange({ elevationScale: v as number })} />
          </Box>
        )}
        <Box sx={{ width: 110 }}>
          <Typography variant="caption" color="text.secondary">opacity</Typography>
          <Slider size="small" min={0.1} max={1} step={0.05} value={L.opacity}
            onChange={(_, v) => onChange({ opacity: v as number })} />
        </Box>
        <Box sx={{ flexGrow: 1 }} />
        {canRemove && (
          <IconButton size="small" onClick={onRemove}><DeleteIcon fontSize="small" /></IconButton>
        )}
      </Stack>
    </Box>
  );
}
