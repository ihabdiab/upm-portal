import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Alert, Box, Button, Card, CardContent, Chip, Dialog, DialogContent, DialogTitle,
  Divider, IconButton, MenuItem, Stack, Table, TableBody, TableCell, TableHead,
  TableRow, TextField, Tooltip, Typography,
} from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import DeleteIcon from "@mui/icons-material/Delete";
import ArrowUpwardIcon from "@mui/icons-material/ArrowUpward";
import ArrowDownwardIcon from "@mui/icons-material/ArrowDownward";
import InsightsIcon from "@mui/icons-material/Insights";
import ReactECharts from "echarts-for-react";
import { api } from "../api/client";
import type { TableSummary } from "../api/types";

// ---- operation model + SQL compiler (Data-Wrangler-style, compiled to DuckDB SQL) ----
type Op =
  | { kind: "filter"; col: string; op: string; value: string }
  | { kind: "sort"; col: string; dir: "asc" | "desc" }
  | { kind: "select"; cols: string[] }
  | { kind: "drop"; cols: string[] }
  | { kind: "derive"; name: string; expr: string }
  | { kind: "rename"; col: string; newName: string }
  | { kind: "cast"; col: string; type: string }
  | { kind: "fillna"; col: string; value: string }
  | { kind: "dropna"; col: string }
  | { kind: "dedupe" }
  | { kind: "limit"; n: number };

const q = (id: string) => `"${id.replace(/"/g, '""')}"`;
const isNum = (v: string) => v.trim() !== "" && !isNaN(Number(v));
const lit = (v: string) => (isNum(v) ? v : `'${String(v).replace(/'/g, "''")}'`);
const CAST_TYPES = ["VARCHAR", "DOUBLE", "BIGINT", "INTEGER", "DATE", "TIMESTAMP", "BOOLEAN"];
const FILTER_OPS = ["=", "!=", ">", ">=", "<", "<=", "like", "in", "is null", "is not null"];

function compile(table: string, ops: Op[]): string {
  if (!table) return "";
  let sql = `SELECT * FROM ${q(table)}`;
  for (const op of ops) {
    const inner = `(${sql})`;
    if (op.kind === "filter") {
      if (!op.col) continue;
      const c = q(op.col);
      if (op.op === "is null") sql = `SELECT * FROM ${inner} WHERE ${c} IS NULL`;
      else if (op.op === "is not null") sql = `SELECT * FROM ${inner} WHERE ${c} IS NOT NULL`;
      else if (op.op === "in") {
        const items = op.value.split(",").map((s) => lit(s.trim())).filter(Boolean).join(", ");
        sql = `SELECT * FROM ${inner} WHERE ${c} IN (${items || "NULL"})`;
      } else {
        const o = op.op === "like" ? "LIKE" : op.op;
        sql = `SELECT * FROM ${inner} WHERE ${c} ${o} ${lit(op.value)}`;
      }
    } else if (op.kind === "sort" && op.col) {
      sql = `SELECT * FROM ${inner} ORDER BY ${q(op.col)} ${op.dir.toUpperCase()}`;
    } else if (op.kind === "select" && op.cols.length) {
      sql = `SELECT ${op.cols.map(q).join(", ")} FROM ${inner}`;
    } else if (op.kind === "drop" && op.cols.length) {
      sql = `SELECT * EXCLUDE (${op.cols.map(q).join(", ")}) FROM ${inner}`;
    } else if (op.kind === "derive" && op.name && op.expr) {
      sql = `SELECT *, (${op.expr}) AS ${q(op.name)} FROM ${inner}`;
    } else if (op.kind === "rename" && op.col && op.newName) {
      sql = `SELECT * EXCLUDE (${q(op.col)}), ${q(op.col)} AS ${q(op.newName)} FROM ${inner}`;
    } else if (op.kind === "cast" && op.col) {
      sql = `SELECT * REPLACE (CAST(${q(op.col)} AS ${op.type}) AS ${q(op.col)}) FROM ${inner}`;
    } else if (op.kind === "fillna" && op.col) {
      sql = `SELECT * REPLACE (COALESCE(${q(op.col)}, ${lit(op.value)}) AS ${q(op.col)}) FROM ${inner}`;
    } else if (op.kind === "dropna" && op.col) {
      sql = `SELECT * FROM ${inner} WHERE ${q(op.col)} IS NOT NULL`;
    } else if (op.kind === "dedupe") {
      sql = `SELECT DISTINCT * FROM ${inner}`;
    } else if (op.kind === "limit") {
      sql = `SELECT * FROM ${inner} LIMIT ${Math.max(1, op.n || 1000)}`;
    }
  }
  return sql;
}

interface ColProfile {
  name: string; type: string; numeric: boolean; count: number; non_null: number;
  nulls: number; distinct: number; min: any; max: any; mean: any;
}

export default function WranglePage() {
  const nav = useNavigate();
  const [tables, setTables] = useState<string[]>([]);
  const [table, setTable] = useState("");
  const [baseCols, setBaseCols] = useState<string[]>([]);
  const [ops, setOps] = useState<Op[]>([]);
  const [rows, setRows] = useState<any[]>([]);
  const [profile, setProfile] = useState<ColProfile[]>([]);
  const [rowCount, setRowCount] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dist, setDist] = useState<{ col: string; data: any } | null>(null);
  const [target, setTarget] = useState("");
  const [saveMsg, setSaveMsg] = useState<string | null>(null);
  const debounce = useRef<any>(null);

  const sql = useMemo(() => compile(table, ops), [table, ops]);
  const cols = profile.length ? profile.map((p) => p.name) : baseCols;

  useEffect(() => {
    api.get<TableSummary[]>("/catalog/tables").then(({ data }) => setTables(data.map((t) => t.table_name)));
  }, []);

  function chooseTable(t: string) {
    setTable(t);
    setOps([]);
    setTarget(`${t}_clean`);
    api.get(`/catalog/tables/${t}`).then(({ data }) => setBaseCols(data.columns.map((c: any) => c.name)));
  }

  // Recompute preview + profile when the compiled SQL changes (debounced).
  useEffect(() => {
    if (!sql) { setRows([]); setProfile([]); setRowCount(null); return; }
    clearTimeout(debounce.current);
    debounce.current = setTimeout(async () => {
      setBusy(true); setErr(null);
      try {
        const [prev, prof] = await Promise.all([
          api.post("/duckdb/preview", { sql, limit: 100 }),
          api.post("/wrangle/profile", { sql }),
        ]);
        setRows(prev.data.rows);
        setProfile(prof.data.columns);
        setRowCount(prof.data.row_count);
      } catch (e: any) {
        setErr(e?.response?.data?.detail || "query error");
      } finally {
        setBusy(false);
      }
    }, 400);
    return () => clearTimeout(debounce.current);
  }, [sql]);

  function addOp(op: Op) { setOps((o) => [...o, op]); }
  function setOp(i: number, patch: any) { setOps((o) => o.map((x, j) => (j === i ? { ...x, ...patch } : x))); }
  function removeOp(i: number) { setOps((o) => o.filter((_, j) => j !== i)); }
  function moveOp(i: number, d: number) {
    setOps((o) => {
      const n = [...o]; const j = i + d;
      if (j < 0 || j >= n.length) return o;
      [n[i], n[j]] = [n[j], n[i]]; return n;
    });
  }

  async function showDist(p: ColProfile) {
    setDist({ col: p.name, data: null });
    const { data } = await api.post("/wrangle/column", { sql, column: p.name, numeric: p.numeric });
    setDist({ col: p.name, data });
  }

  async function save(run: boolean) {
    setBusy(true); setSaveMsg(null); setErr(null);
    try {
      const { data: job } = await api.post("/jobs", {
        name: `wrangle_${target}`,
        source: { kind: "duckdb_query", duckdb_sql: sql },
        target_table: target, schedule: { every: "1d" }, load_mode: "full",
      });
      if (run) await api.post(`/jobs/${job.id}/run`);
      setSaveMsg(`Saved transform job → "${target}".${run ? " Loaded now." : ""}`);
    } catch (e: any) {
      setErr(e?.response?.data?.detail || "save failed");
    } finally {
      setBusy(false);
    }
  }

  const ADD_OPS: { label: string; make: () => Op }[] = [
    { label: "Filter", make: () => ({ kind: "filter", col: cols[0] || "", op: "=", value: "" }) },
    { label: "Sort", make: () => ({ kind: "sort", col: cols[0] || "", dir: "asc" }) },
    { label: "Keep columns", make: () => ({ kind: "select", cols: [] }) },
    { label: "Drop columns", make: () => ({ kind: "drop", cols: [] }) },
    { label: "Derive", make: () => ({ kind: "derive", name: "new_col", expr: "" }) },
    { label: "Rename", make: () => ({ kind: "rename", col: cols[0] || "", newName: "" }) },
    { label: "Cast type", make: () => ({ kind: "cast", col: cols[0] || "", type: "DOUBLE" }) },
    { label: "Fill missing", make: () => ({ kind: "fillna", col: cols[0] || "", value: "0" }) },
    { label: "Drop missing", make: () => ({ kind: "dropna", col: cols[0] || "" }) },
    { label: "Dedupe", make: () => ({ kind: "dedupe" }) },
    { label: "Limit", make: () => ({ kind: "limit", n: 1000 }) },
  ];

  return (
    <Box>
      <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 0.5 }}>
        <InsightsIcon color="primary" />
        <Typography variant="h5">Wrangle</Typography>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Profile and clean a DuckDB table interactively. Each step compiles to SQL; save the result
        as a repeatable transform job — like a data-wrangler, but SQL-native and automatable.
      </Typography>

      {err && <Alert severity="error" sx={{ mb: 2 }} onClose={() => setErr(null)}>{err}</Alert>}
      {saveMsg && (
        <Alert severity="success" sx={{ mb: 2 }} action={
          <Button color="inherit" size="small" onClick={() => nav("/catalog")}>Catalog</Button>
        } onClose={() => setSaveMsg(null)}>{saveMsg}</Alert>
      )}

      <Stack direction={{ xs: "column", lg: "row" }} spacing={2}>
        {/* left: source + operation stack */}
        <Box sx={{ width: { xs: "100%", lg: 380 }, flexShrink: 0 }}>
          <Card variant="outlined" sx={{ mb: 2 }}>
            <CardContent>
              <TextField select fullWidth label="Source table" value={table}
                onChange={(e) => chooseTable(e.target.value)}>
                {tables.map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}
              </TextField>
              {rowCount != null && (
                <Typography variant="caption" color="text.secondary">
                  {rowCount.toLocaleString()} rows · {profile.length} columns {busy ? "· …" : ""}
                </Typography>
              )}
            </CardContent>
          </Card>

          {table && (
            <Card variant="outlined">
              <CardContent>
                <Typography variant="subtitle2" gutterBottom>Operations ({ops.length})</Typography>
                <Stack spacing={1.5}>
                  {ops.map((op, i) => (
                    <Box key={i} sx={{ p: 1, border: 1, borderColor: "divider", borderRadius: 1 }}>
                      <Stack direction="row" alignItems="center" sx={{ mb: 0.5 }}>
                        <Chip size="small" color="primary" variant="outlined" label={op.kind} />
                        <Box sx={{ flexGrow: 1 }} />
                        <IconButton size="small" onClick={() => moveOp(i, -1)}><ArrowUpwardIcon fontSize="inherit" /></IconButton>
                        <IconButton size="small" onClick={() => moveOp(i, 1)}><ArrowDownwardIcon fontSize="inherit" /></IconButton>
                        <IconButton size="small" onClick={() => removeOp(i)}><DeleteIcon fontSize="inherit" /></IconButton>
                      </Stack>
                      <OpEditor op={op} cols={cols} onChange={(p) => setOp(i, p)} />
                    </Box>
                  ))}
                </Stack>
                <Divider sx={{ my: 1.5 }} />
                <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5 }}>
                  {ADD_OPS.map((a) => (
                    <Button key={a.label} size="small" variant="outlined" startIcon={<AddIcon />}
                      onClick={() => addOp(a.make())}>{a.label}</Button>
                  ))}
                </Box>
              </CardContent>
            </Card>
          )}
        </Box>

        {/* right: profile + grid + generated SQL + save */}
        <Box sx={{ flexGrow: 1, minWidth: 0 }}>
          {!table && <Typography color="text.secondary">Pick a source table to begin.</Typography>}

          {table && profile.length > 0 && (
            <Card variant="outlined" sx={{ mb: 2 }}>
              <CardContent>
                <Typography variant="subtitle2" gutterBottom>Column profile (click a column for its distribution)</Typography>
                <Box sx={{ display: "flex", gap: 1, overflowX: "auto", pb: 1 }}>
                  {profile.map((p) => {
                    const missPct = p.count ? Math.round((p.nulls / p.count) * 100) : 0;
                    return (
                      <Box key={p.name} onClick={() => showDist(p)}
                        sx={{ minWidth: 150, p: 1, border: 1, borderColor: "divider", borderRadius: 1,
                          cursor: "pointer", "&:hover": { borderColor: "primary.main" } }}>
                        <Tooltip title={p.name}>
                          <Typography variant="body2" fontWeight={700} noWrap>{p.name}</Typography>
                        </Tooltip>
                        <Chip size="small" variant="outlined" label={p.type} sx={{ my: 0.5, maxWidth: "100%" }} />
                        <Typography variant="caption" display="block" color={missPct ? "warning.main" : "text.secondary"}>
                          {missPct}% missing
                        </Typography>
                        <Typography variant="caption" display="block" color="text.secondary">
                          {p.distinct.toLocaleString()} distinct
                        </Typography>
                        {p.numeric && p.mean != null && (
                          <Typography variant="caption" display="block" color="text.secondary">
                            μ {Number(p.mean).toLocaleString(undefined, { maximumFractionDigits: 2 })}
                          </Typography>
                        )}
                      </Box>
                    );
                  })}
                </Box>
              </CardContent>
            </Card>
          )}

          {table && (
            <Card variant="outlined" sx={{ mb: 2 }}>
              <CardContent sx={{ pb: 1 }}>
                <Typography variant="subtitle2" gutterBottom>Preview (first 100 rows)</Typography>
                <Box sx={{ maxHeight: 420, overflow: "auto" }}>
                  <Table size="small" stickyHeader>
                    <TableHead>
                      <TableRow>
                        {(rows[0] ? Object.keys(rows[0]) : cols).map((c) => (
                          <TableCell key={c} sx={{ fontWeight: 700, whiteSpace: "nowrap" }}>{c}</TableCell>
                        ))}
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {rows.map((r, i) => (
                        <TableRow key={i} hover>
                          {Object.keys(rows[0]).map((c) => (
                            <TableCell key={c} sx={{ whiteSpace: "nowrap" }}>{String(r[c] ?? "")}</TableCell>
                          ))}
                        </TableRow>
                      ))}
                      {rows.length === 0 && !busy && (
                        <TableRow><TableCell colSpan={cols.length || 1}>
                          <Typography variant="body2" color="text.secondary">No rows.</Typography>
                        </TableCell></TableRow>
                      )}
                    </TableBody>
                  </Table>
                </Box>
              </CardContent>
            </Card>
          )}

          {table && (
            <Card variant="outlined">
              <CardContent>
                <Typography variant="subtitle2" gutterBottom>Generated SQL</Typography>
                <Box component="pre" sx={{ m: 0, p: 1.5, borderRadius: 2, bgcolor: "grey.900",
                  color: "grey.100", fontSize: 12.5, overflow: "auto", whiteSpace: "pre-wrap" }}>
                  {sql}
                </Box>
                <Stack direction="row" spacing={2} sx={{ mt: 2 }} alignItems="center">
                  <TextField label="Save as table" value={target} onChange={(e) => setTarget(e.target.value)} sx={{ width: 220 }} />
                  <Button variant="outlined" onClick={() => save(false)} disabled={busy || !target}>Save job</Button>
                  <Button variant="contained" onClick={() => save(true)} disabled={busy || !target}>Save & run</Button>
                </Stack>
              </CardContent>
            </Card>
          )}
        </Box>
      </Stack>

      <Dialog open={!!dist} onClose={() => setDist(null)} maxWidth="sm" fullWidth>
        <DialogTitle>Distribution — {dist?.col}</DialogTitle>
        <DialogContent>
          {!dist?.data ? <Typography variant="body2" color="text.secondary">Loading…</Typography> : (
            <ReactECharts style={{ height: 320 }} notMerge option={distOption(dist.data)} />
          )}
        </DialogContent>
      </Dialog>
    </Box>
  );
}

function distOption(data: any): any {
  if (data.kind === "numeric") {
    return {
      tooltip: { trigger: "axis" },
      grid: { left: 50, right: 16, top: 20, bottom: 40, containLabel: true },
      xAxis: { type: "category", data: (data.bins || []).map((b: any) => b.x) },
      yAxis: { type: "value" },
      series: [{ type: "bar", data: (data.bins || []).map((b: any) => b.count), itemStyle: { color: "#4355b9" } }],
    };
  }
  return {
    tooltip: { trigger: "axis" },
    grid: { left: 60, right: 16, top: 20, bottom: 80, containLabel: true },
    xAxis: { type: "category", data: (data.values || []).map((v: any) => String(v.value)), axisLabel: { rotate: 35 } },
    yAxis: { type: "value" },
    series: [{ type: "bar", data: (data.values || []).map((v: any) => v.count), itemStyle: { color: "#00696e" } }],
  };
}

// ---- per-op editor ----
function OpEditor({ op, cols, onChange }: { op: Op; cols: string[]; onChange: (p: any) => void }) {
  const colSel = (val: string, key = "col") => (
    <TextField select size="small" label="column" value={val} sx={{ minWidth: 130 }}
      onChange={(e) => onChange({ [key]: e.target.value })}>
      {cols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
    </TextField>
  );
  if (op.kind === "filter") {
    const noVal = op.op === "is null" || op.op === "is not null";
    return (
      <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
        {colSel(op.col)}
        <TextField select size="small" label="op" value={op.op} sx={{ width: 110 }}
          onChange={(e) => onChange({ op: e.target.value })}>
          {FILTER_OPS.map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}
        </TextField>
        {!noVal && <TextField size="small" label="value" value={op.value} onChange={(e) => onChange({ value: e.target.value })} />}
      </Stack>
    );
  }
  if (op.kind === "sort") return (
    <Stack direction="row" spacing={1}>{colSel(op.col)}
      <TextField select size="small" label="dir" value={op.dir} sx={{ width: 100 }} onChange={(e) => onChange({ dir: e.target.value })}>
        <MenuItem value="asc">asc</MenuItem><MenuItem value="desc">desc</MenuItem>
      </TextField>
    </Stack>
  );
  if (op.kind === "select" || op.kind === "drop") return (
    <TextField select size="small" fullWidth label="columns" SelectProps={{ multiple: true }} value={op.cols}
      onChange={(e) => onChange({ cols: e.target.value })}>
      {cols.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
    </TextField>
  );
  if (op.kind === "derive") return (
    <Stack direction="row" spacing={1}>
      <TextField size="small" label="new name" value={op.name} sx={{ width: 130 }} onChange={(e) => onChange({ name: e.target.value })} />
      <TextField size="small" fullWidth label="SQL expression" value={op.expr} placeholder='"TRAFFIC_3G" + "TRAFFIC_2G"' onChange={(e) => onChange({ expr: e.target.value })} />
    </Stack>
  );
  if (op.kind === "rename") return (
    <Stack direction="row" spacing={1}>{colSel(op.col)}
      <TextField size="small" label="new name" value={op.newName} onChange={(e) => onChange({ newName: e.target.value })} />
    </Stack>
  );
  if (op.kind === "cast") return (
    <Stack direction="row" spacing={1}>{colSel(op.col)}
      <TextField select size="small" label="type" value={op.type} sx={{ width: 130 }} onChange={(e) => onChange({ type: e.target.value })}>
        {CAST_TYPES.map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}
      </TextField>
    </Stack>
  );
  if (op.kind === "fillna") return (
    <Stack direction="row" spacing={1}>{colSel(op.col)}
      <TextField size="small" label="fill with" value={op.value} onChange={(e) => onChange({ value: e.target.value })} />
    </Stack>
  );
  if (op.kind === "dropna") return colSel(op.col);
  if (op.kind === "limit") return (
    <TextField size="small" type="number" label="rows" value={op.n} onChange={(e) => onChange({ n: Number(e.target.value) })} />
  );
  return <Typography variant="caption" color="text.secondary">removes duplicate rows</Typography>;
}
