import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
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
  Stack,
  Switch,
  TextField,
  Typography,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import DeleteIcon from "@mui/icons-material/Delete";
import AddIcon from "@mui/icons-material/Add";
import DragIndicatorIcon from "@mui/icons-material/DragIndicator";
import { api } from "../api/client";
import type { ProjectOut, TableSummary, Widget } from "../api/types";
import WidgetRenderer, { effectiveViz } from "../components/WidgetRenderer";
import DashboardGrid from "../components/DashboardGrid";
import { CHART_TYPES, sanitizeQuery } from "../components/charts/util";

const ROW_H = 40;

const TYPES = [...CHART_TYPES, "kpi", "table"];
const AGG_FNS = ["sum", "avg", "min", "max", "count", "count_distinct", "median", "stddev"];

function blankWidget(): Widget {
  return {
    id: `w${Math.random().toString(36).slice(2, 8)}`,
    type: "bar",
    title: "New widget",
    source: { table: "" },
    query: { columns: [], aggregations: [], groupBy: [], sort: [], limit: 1000 },
    viz: {},
    grid: { x: 0, y: 0, w: 6, h: 5 },
  } as Widget;
}

export default function DashboardBuilderPage() {
  const nav = useNavigate();
  const { id } = useParams();
  const editing = !!id;

  const [projects, setProjects] = useState<ProjectOut[]>([]);
  const [projectId, setProjectId] = useState<number | "">("");
  const [name, setName] = useState("New dashboard");
  const [widgets, setWidgets] = useState<Widget[]>([blankWidget()]);
  const [tables, setTables] = useState<string[]>([]);
  const [colsByTable, setColsByTable] = useState<Record<string, string[]>>({});
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Per-widget: render the live preview as a raw result table instead of the chart,
  // so you can inspect the query output and judge which chart type fits.
  const [tablePreview, setTablePreview] = useState<Record<string, boolean>>({});

  useEffect(() => {
    api.get<ProjectOut[]>("/projects").then(({ data }) => setProjects(data));
    api.get<TableSummary[]>("/catalog/tables").then(({ data }) => setTables(data.map((t) => t.table_name)));
  }, []);

  useEffect(() => {
    if (!editing) return;
    api.get(`/dashboards/${id}`).then(({ data }) => {
      setName(data.name);
      setProjectId(data.project_id);
      setWidgets(data.definition.widgets ?? []);
    });
  }, [id]);

  async function ensureCols(table: string) {
    if (!table || colsByTable[table]) return;
    const { data } = await api.get(`/catalog/tables/${table}`);
    setColsByTable((m) => ({ ...m, [table]: data.columns.map((c: any) => c.name) }));
  }

  function update(i: number, patch: Partial<Widget>) {
    setWidgets((ws) => ws.map((w, j) => (j === i ? { ...w, ...patch } : w)));
  }
  function updateQuery(i: number, patch: Record<string, any>) {
    setWidgets((ws) => ws.map((w, j) => (j === i ? { ...w, query: { ...w.query, ...patch } } : w)));
  }
  function updateViz(i: number, patch: Record<string, any>) {
    setWidgets((ws) => ws.map((w, j) => (j === i ? { ...w, viz: { ...w.viz, ...patch } } : w)));
  }
  function applyLayout(next: Record<string, { x: number; y: number; w: number; h: number }>) {
    setWidgets((ws) => ws.map((w) => (next[w.id] ? { ...w, grid: next[w.id] } : w)));
  }

  async function save() {
    setBusy(true);
    setErr(null);
    try {
      // Drop untouched-blank widgets; require a table on everything the user actually configured.
      const kept = widgets.filter(
        (w) => w.source.table || (w.query.aggregations ?? []).length > 0 || w.title !== "New widget",
      );
      const missing = kept.find((w) => !w.source.table);
      if (missing) {
        throw new Error(
          `Widget "${missing.title || "(untitled)"}" has no table — pick one or remove it.`,
        );
      }
      // The builder tracks the table on widget.source; the query contract requires it on
      // query.table (same merge WidgetRenderer does at render time). sanitizeQuery also strips
      // half-edited aggregations/sorts so the save never 422s on incomplete editor state.
      const cleanWidgets = kept.map((w) => ({
        ...w,
        query: sanitizeQuery({ ...w.query, table: w.source.table }),
      }));
      const definition = { version: 1, layout: { cols: 12, rowHeight: 40 }, widgets: cleanWidgets };
      if (editing) {
        await api.put(`/dashboards/${id}`, { name, definition });
        nav(`/dashboards/${id}`);
      } else {
        if (projectId === "") throw new Error("pick a project");
        const { data } = await api.post(`/projects/${projectId}/dashboards`, { name, definition });
        nav(`/dashboards/${data.id}`);
      }
    } catch (e: any) {
      const detail = e?.response?.data?.detail;
      setErr(
        typeof detail === "string" ? detail
          : detail ? JSON.stringify(detail)
          : e.message || "save failed",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Box>
      <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ mb: 2 }}>
        <Typography variant="h5">{editing ? "Edit dashboard" : "New dashboard"}</Typography>
        <Stack direction="row" spacing={1}>
          <Button onClick={() => nav("/dashboards")}>Cancel</Button>
          <Button variant="contained" onClick={save} disabled={busy || !name}>Save</Button>
        </Stack>
      </Stack>
      {err && <Alert severity="error" sx={{ mb: 2 }}>{err}</Alert>}

      <Stack direction="row" spacing={2} sx={{ mb: 3 }}>
        <TextField label="Dashboard name" value={name} onChange={(e) => setName(e.target.value)} sx={{ width: 320 }} />
        {!editing && (
          <TextField select label="Project" value={projectId} onChange={(e) => setProjectId(Number(e.target.value))} sx={{ width: 240 }}>
            {projects.map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}
          </TextField>
        )}
      </Stack>

      {widgets.length > 0 && (
        <Card variant="outlined" sx={{ mb: 3, bgcolor: "grey.50" }}>
          <CardContent>
            <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>Arrange layout</Typography>
            <Typography variant="caption" color="text.secondary">
              Drag tiles by their header to move; drag a corner to resize. Positions save with the dashboard.
            </Typography>
            <Box sx={{ mt: 1 }}>
              <DashboardGrid
                widgets={widgets}
                rowHeight={ROW_H}
                editable
                onLayoutChange={applyLayout}
                renderItem={(w) => (
                  <Box sx={{ height: "100%", display: "flex", flexDirection: "column",
                    border: 1, borderColor: "divider", borderRadius: 1, overflow: "hidden", bgcolor: "background.paper" }}>
                    <Stack className="rgl-drag" direction="row" alignItems="center" spacing={0.5}
                      sx={{ px: 0.5, py: 0.25, bgcolor: "grey.100", cursor: "move", borderBottom: 1, borderColor: "divider" }}>
                      <DragIndicatorIcon fontSize="small" sx={{ color: "text.disabled" }} />
                      <Chip size="small" label={w.type} variant="outlined" />
                      <Typography variant="caption" noWrap sx={{ flexGrow: 1 }}>{w.title || "(untitled)"}</Typography>
                    </Stack>
                    <Box sx={{ flexGrow: 1, minHeight: 0 }}>
                      {w.source.table
                        ? <WidgetRenderer widget={w} height={w.grid.h * ROW_H + (w.grid.h - 1) * 16 - 28} />
                        : <Box sx={{ display: "grid", placeItems: "center", height: "100%" }}>
                            <Typography variant="caption" color="text.secondary">pick a table below</Typography>
                          </Box>}
                    </Box>
                  </Box>
                )}
              />
            </Box>
          </CardContent>
        </Card>
      )}

      {widgets.map((w, i) => {
        const cols = colsByTable[w.source.table] ?? [];
        const aggs = (w.query.aggregations ?? []) as any[];
        const groupBy = (w.query.groupBy ?? []) as string[];
        const auto = effectiveViz(w);
        return (
          <Accordion key={w.id} defaultExpanded={widgets.length <= 2}>
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Stack direction="row" spacing={1} alignItems="center" sx={{ width: "100%" }}>
                <Chip size="small" label={w.type} color="primary" variant="outlined" />
                <Typography>{w.title || "(untitled)"}</Typography>
                <Box sx={{ flexGrow: 1 }} />
                <Chip size="small" label={w.source.table || "no table"} />
              </Stack>
            </AccordionSummary>
            <AccordionDetails>
              <Stack direction={{ xs: "column", md: "row" }} spacing={2}>
                <Box sx={{ flex: 1 }}>
                  <Stack spacing={2}>
                    <Stack direction="row" spacing={2}>
                      <TextField select label="Type" value={w.type} onChange={(e) => update(i, { type: e.target.value as any })} sx={{ width: 130 }}>
                        {TYPES.map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}
                      </TextField>
                      <TextField label="Title" value={w.title} onChange={(e) => update(i, { title: e.target.value })} fullWidth />
                    </Stack>

                    <TextField select label="Table" value={w.source.table}
                      onChange={(e) => { update(i, { source: { table: e.target.value } }); ensureCols(e.target.value); }}>
                      {tables.map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}
                    </TextField>

                    <Divider textAlign="left"><Typography variant="caption">Data — pick ONE of the two ways</Typography></Divider>
                    <TextField select label="Raw columns (no aggregation)"
                      SelectProps={{ multiple: true }} value={(w.query.columns ?? []) as string[]}
                      onChange={(e) => updateQuery(i, { columns: e.target.value as any })}
                      helperText="Use when the data is already one row per point (e.g. DATE_ID + a KPI per row). First pick = X axis, second = Y. Leave empty if you aggregate below.">
                      {cols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
                    </TextField>

                    <Divider textAlign="left"><Typography variant="caption">… or Aggregations (collapse many rows per point)</Typography></Divider>
                    {aggs.map((a, ai) => (
                      <Stack key={ai} direction="row" spacing={1} alignItems="center">
                        <TextField select label="fn" value={a.fn} sx={{ width: 130 }}
                          onChange={(e) => { const na = [...aggs]; na[ai] = { ...a, fn: e.target.value }; updateQuery(i, { aggregations: na }); }}>
                          {AGG_FNS.map((f) => <MenuItem key={f} value={f}>{f}</MenuItem>)}
                        </TextField>
                        <TextField select label="column" value={a.col ?? ""} sx={{ minWidth: 160 }}
                          onChange={(e) => { const na = [...aggs]; na[ai] = { ...a, col: e.target.value }; updateQuery(i, { aggregations: na }); }}>
                          <MenuItem value="">(none / count*)</MenuItem>
                          {cols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
                        </TextField>
                        <TextField label="as" value={a.as ?? ""} sx={{ width: 120 }}
                          onChange={(e) => { const na = [...aggs]; na[ai] = { ...a, as: e.target.value }; updateQuery(i, { aggregations: na }); }} />
                        <IconButton size="small" onClick={() => updateQuery(i, { aggregations: aggs.filter((_, k) => k !== ai) })}><DeleteIcon fontSize="small" /></IconButton>
                      </Stack>
                    ))}
                    <Button size="small" startIcon={<AddIcon />} onClick={() => updateQuery(i, { aggregations: [...aggs, { fn: "sum", col: "", as: `m${aggs.length + 1}` }] })}>
                      Add aggregation
                    </Button>

                    <TextField select label="Group by" SelectProps={{ multiple: true }} value={groupBy}
                      onChange={(e) => updateQuery(i, { groupBy: e.target.value as any })}>
                      {cols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
                    </TextField>

                    <Stack direction="row" spacing={2}>
                      <TextField label="Limit" type="number" value={w.query.limit ?? 1000}
                        onChange={(e) => updateQuery(i, { limit: Number(e.target.value) })} sx={{ width: 120 }} />
                      <TextField select label="Sort col" value={w.query.sort?.[0]?.col ?? ""} sx={{ minWidth: 160 }}
                        onChange={(e) => updateQuery(i, { sort: e.target.value ? [{ col: e.target.value, dir: w.query.sort?.[0]?.dir ?? "asc" }] : [] })}>
                        <MenuItem value="">(none)</MenuItem>
                        {[...cols, ...aggs.map((a) => a.as)].map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
                      </TextField>
                      <TextField select label="Dir" value={w.query.sort?.[0]?.dir ?? "asc"} sx={{ width: 110 }} disabled={!w.query.sort?.[0]}
                        onChange={(e) => updateQuery(i, { sort: [{ col: w.query.sort[0].col, dir: e.target.value }] })}>
                        <MenuItem value="asc">asc</MenuItem>
                        <MenuItem value="desc">desc</MenuItem>
                      </TextField>
                    </Stack>

                    <Divider textAlign="left"><Typography variant="caption">Visualization (auto-mapped from the query — override only if needed)</Typography></Divider>
                    {w.type === "kpi" && (
                      <Stack direction="row" spacing={2}>
                        <TextField label="Value field" value={w.viz.value ?? ""} placeholder={auto.value} helperText={!w.viz.value ? `auto: ${auto.value}` : " "} onChange={(e) => updateViz(i, { value: e.target.value })} sx={{ width: 160 }} />
                        <TextField label="Unit" value={w.viz.unit ?? ""} onChange={(e) => updateViz(i, { unit: e.target.value })} sx={{ width: 120 }} />
                        <TextField label="Precision" type="number" value={w.viz.precision ?? 2} onChange={(e) => updateViz(i, { precision: Number(e.target.value) })} sx={{ width: 120 }} />
                      </Stack>
                    )}
                    {w.type === "gauge" && (
                      <Stack direction="row" spacing={2}>
                        <TextField label="Value field" value={w.viz.value ?? ""} placeholder={auto.value} onChange={(e) => updateViz(i, { value: e.target.value })} sx={{ width: 160 }} />
                        <TextField label="Min" type="number" value={w.viz.min ?? ""} onChange={(e) => updateViz(i, { min: e.target.value === "" ? undefined : Number(e.target.value) })} sx={{ width: 100 }} />
                        <TextField label="Max" type="number" value={w.viz.max ?? ""} onChange={(e) => updateViz(i, { max: e.target.value === "" ? undefined : Number(e.target.value) })} sx={{ width: 100 }} />
                        <TextField label="Unit" value={w.viz.unit ?? ""} onChange={(e) => updateViz(i, { unit: e.target.value })} sx={{ width: 100 }} />
                      </Stack>
                    )}
                    {w.type === "heatmap" && (
                      <Stack direction="row" spacing={2}>
                        <TextField label="X category" value={w.viz.x ?? ""} placeholder={auto.x ?? ""} onChange={(e) => updateViz(i, { x: e.target.value })} sx={{ width: 150 }} />
                        <TextField label="Y category" value={w.viz.y ?? ""} onChange={(e) => updateViz(i, { y: e.target.value })} sx={{ width: 150 }} />
                        <TextField label="Value field" value={w.viz.value ?? ""} placeholder={auto.value} onChange={(e) => updateViz(i, { value: e.target.value })} sx={{ width: 150 }} />
                      </Stack>
                    )}
                    {w.type === "table" && (
                      <Typography variant="caption" color="text.secondary">Table shows the query result columns directly.</Typography>
                    )}
                    {!["kpi", "gauge", "heatmap", "table"].includes(w.type) && (
                      <Stack direction="row" spacing={2} flexWrap="wrap" useFlexGap alignItems="center">
                        <TextField label="X / name" value={w.viz.x ?? ""} placeholder={auto.x ?? ""} helperText={!w.viz.x && auto.x ? `auto: ${auto.x}` : " "} onChange={(e) => updateViz(i, { x: e.target.value })} sx={{ width: 150 }} />
                        <TextField label="Y / value" value={w.viz.y ?? ""} placeholder={auto.y ?? ""} helperText={!w.viz.y && auto.y ? `auto: ${auto.y}` : " "} onChange={(e) => updateViz(i, { y: e.target.value })} sx={{ width: 150 }} />
                        {["line", "area", "sunburst"].includes(w.type) && (
                          <TextField label="Series" value={w.viz.series ?? ""} placeholder={auto.series ?? ""} helperText={!w.viz.series && auto.series ? `auto: ${auto.series}` : " "} onChange={(e) => updateViz(i, { series: e.target.value })} sx={{ width: 150 }} />
                        )}
                        {w.type === "pie" && (
                          <FormControlLabel control={<Switch size="small" checked={!!w.viz.donut} onChange={(e) => updateViz(i, { donut: e.target.checked })} />} label={<Typography variant="caption">donut</Typography>} />
                        )}
                        {["bar", "area"].includes(w.type) && (
                          <FormControlLabel control={<Switch size="small" checked={!!w.viz.stack} onChange={(e) => updateViz(i, { stack: e.target.checked })} />} label={<Typography variant="caption">stacked</Typography>} />
                        )}
                      </Stack>
                    )}

                    <Divider textAlign="left"><Typography variant="caption">Layout</Typography></Divider>
                    <Stack direction="row" spacing={2} alignItems="center">
                      <Typography variant="caption" color="text.secondary">
                        Position {w.grid.w}×{w.grid.h} at ({w.grid.x},{w.grid.y}) — drag/resize in the
                        “Arrange layout” canvas above.
                      </Typography>
                      <Box sx={{ flexGrow: 1 }} />
                      <Button color="error" startIcon={<DeleteIcon />} onClick={() => setWidgets((ws) => ws.filter((_, j) => j !== i))}>
                        Remove widget
                      </Button>
                    </Stack>
                  </Stack>
                </Box>

                <Box sx={{ width: { xs: "100%", md: 380 }, minHeight: 260 }}>
                  <Stack direction="row" alignItems="center" justifyContent="space-between">
                    <Typography variant="caption" color="text.secondary">Live preview</Typography>
                    <FormControlLabel
                      labelPlacement="start"
                      label={<Typography variant="caption" color="text.secondary">view result as table</Typography>}
                      control={
                        <Switch
                          size="small"
                          checked={!!tablePreview[w.id]}
                          onChange={(e) => setTablePreview((t) => ({ ...t, [w.id]: e.target.checked }))}
                        />
                      }
                    />
                  </Stack>
                  {w.source.table ? (
                    <Box sx={{ height: 260 }}>
                      <WidgetRenderer
                        widget={tablePreview[w.id] ? { ...w, type: "table" } : w}
                        height={260}
                      />
                    </Box>
                  ) : (
                    <Card variant="outlined" sx={{ height: 260, display: "grid", placeItems: "center" }}>
                      <Typography variant="body2" color="text.secondary">Pick a table to preview</Typography>
                    </Card>
                  )}
                </Box>
              </Stack>
            </AccordionDetails>
          </Accordion>
        );
      })}

      <Button sx={{ mt: 2 }} startIcon={<AddIcon />} onClick={() => setWidgets((ws) => [...ws, blankWidget()])}>
        Add widget
      </Button>
    </Box>
  );
}
