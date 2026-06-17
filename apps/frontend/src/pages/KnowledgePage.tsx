import { useEffect, useMemo, useRef, useState } from "react";
import {
  Alert, Box, Button, Chip, CircularProgress, IconButton, InputAdornment, List, ListItemButton,
  ListItemText, Paper, Stack, TextField, Typography,
} from "@mui/material";
import SearchIcon from "@mui/icons-material/Search";
import HubOutlinedIcon from "@mui/icons-material/HubOutlined";
import RefreshIcon from "@mui/icons-material/Refresh";
import ReactECharts from "echarts-for-react";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";

interface GNode { id: string; type: string; label: string; props?: any }
interface GEdge { src: string; dst: string; rel: string }
interface Graph { nodes: GNode[]; edges: GEdge[]; truncated?: boolean; root?: string }

const CATS = ["incident", "area", "site", "cell", "doc"];
const SIZE: Record<string, number> = { incident: 38, area: 30, site: 18, cell: 12, doc: 22 };

function buildOption(g: Graph, root?: string) {
  return {
    tooltip: { formatter: (p: any) => (p.dataType === "edge" ? p.data.rel : `${p.data.name}<br/><i>${p.data.kind}</i>`) },
    legend: [{ data: CATS, top: 0 }],
    series: [{
      type: "graph", layout: "force", roam: true, draggable: true,
      force: { repulsion: 160, edgeLength: 90, gravity: 0.08 },
      categories: CATS.map((c) => ({ name: c })),
      label: { show: true, position: "right", formatter: "{b}", fontSize: 10 },
      edgeLabel: { show: false },
      emphasis: { focus: "adjacency", label: { show: true } },
      lineStyle: { opacity: 0.55, curveness: 0.08, width: 1.2 },
      data: g.nodes.map((n) => ({
        id: n.id, name: n.label, kind: n.type,
        category: Math.max(0, CATS.indexOf(n.type)),
        symbolSize: (SIZE[n.type] ?? 14) * (n.id === root ? 1.6 : 1),
        itemStyle: n.id === root ? { borderColor: "#111", borderWidth: 2 } : undefined,
      })),
      links: g.edges.map((e) => ({ source: e.src, target: e.dst, rel: e.rel })),
    }],
  };
}

export default function KnowledgePage() {
  const { has } = useAuth();
  const canBuild = has("job:author");
  const [stats, setStats] = useState<any>(null);
  const [graph, setGraph] = useState<Graph | null>(null);
  const [root, setRoot] = useState<string | undefined>();
  const [q, setQ] = useState("");
  const [results, setResults] = useState<GNode[]>([]);
  const [selected, setSelected] = useState<GNode | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const chartRef = useRef<any>(null);

  function loadStats() { api.get("/graph/stats").then(({ data }) => setStats(data)).catch(() => {}); }
  function loadOverview() {
    setBusy(true); setRoot(undefined);
    api.get<Graph>("/graph/subgraph", { params: { max_nodes: 250 } })
      .then(({ data }) => setGraph(data)).finally(() => setBusy(false));
  }
  useEffect(() => { loadStats(); loadOverview(); /* eslint-disable-next-line */ }, []);

  async function build() {
    setBusy(true); setErr(null);
    try { await api.post("/graph/build", {}); loadStats(); loadOverview(); }
    catch (e: any) { setErr(e?.response?.data?.detail || e.message); }
    finally { setBusy(false); }
  }
  async function doSearch(text: string) {
    setQ(text);
    if (!text.trim()) { setResults([]); return; }
    try { const { data } = await api.get("/graph/search", { params: { q: text } }); setResults(data.results); }
    catch { setResults([]); }
  }
  async function focusNode(n: GNode) {
    setSelected(n); setBusy(true); setRoot(n.id);
    try { const { data } = await api.get<Graph>(`/graph/node/${encodeURIComponent(n.id)}/ego`, { params: { depth: 2 } }); setGraph(data); }
    finally { setBusy(false); }
  }

  const option = useMemo(() => (graph ? buildOption(graph, root) : null), [graph, root]);

  const onEvents = {
    click: (p: any) => {
      if (p.dataType === "node") focusNode({ id: p.data.id, type: p.data.kind, label: p.data.name });
    },
  };

  const empty = stats && stats.nodes === 0;

  return (
    <Box>
      <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 2 }}>
        <HubOutlinedIcon color="primary" />
        <Typography variant="h5">Knowledge graph</Typography>
        {stats && <Chip size="small" label={`${stats.nodes} nodes · ${stats.edges} edges`} />}
        {stats?.by_type && Object.entries(stats.by_type).map(([t, c]: any) => (
          <Chip key={t} size="small" variant="outlined" label={`${t}: ${c}`} />
        ))}
        <Box sx={{ flexGrow: 1 }} />
        <Button size="small" startIcon={<RefreshIcon />} onClick={loadOverview} disabled={busy}>Overview</Button>
        {canBuild && <Button size="small" variant="contained" onClick={build} disabled={busy}>Rebuild</Button>}
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Sites, cells and the areas they sit in — wired to incidents derived from anomalies (and any
        ingested docs). Click a node to explore its neighborhood; the assistant can traverse the same graph.
      </Typography>
      {err && <Alert severity="error" sx={{ mb: 2 }}>{err}</Alert>}
      {empty && (
        <Alert severity="info" sx={{ mb: 2 }}>
          The graph is empty. {canBuild ? "Click Rebuild to construct it from your tables." : "Ask a builder to build it."}
          {" "}From the CLI: <code>upm kg-build --docs path/to/vault</code>.
        </Alert>
      )}

      <Stack direction={{ xs: "column", md: "row" }} spacing={2}>
        <Paper variant="outlined" sx={{ width: { xs: "100%", md: 300 }, p: 1, flexShrink: 0 }}>
          <TextField fullWidth size="small" placeholder="Search nodes…" value={q}
            onChange={(e) => doSearch(e.target.value)}
            InputProps={{ startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> }} />
          <List dense sx={{ maxHeight: 280, overflow: "auto" }}>
            {results.map((n) => (
              <ListItemButton key={n.id} selected={selected?.id === n.id} onClick={() => focusNode(n)}>
                <ListItemText primary={n.label} secondary={n.type}
                  primaryTypographyProps={{ noWrap: true, fontSize: 13 }} />
              </ListItemButton>
            ))}
            {q && results.length === 0 && <Typography variant="caption" sx={{ p: 1 }} color="text.secondary">No matches.</Typography>}
          </List>
          {selected && (
            <Box sx={{ borderTop: 1, borderColor: "divider", pt: 1, mt: 1 }}>
              <Typography variant="subtitle2" noWrap>{selected.label}</Typography>
              <Chip size="small" label={selected.type} sx={{ mb: 1 }} />
              {selected.props && Object.entries(selected.props).map(([k, v]: any) => (
                <Typography key={k} variant="caption" display="block" color="text.secondary">
                  {k}: {String(v)}
                </Typography>
              ))}
              <Button size="small" sx={{ mt: 1 }} onClick={() => focusNode(selected)}>Re-center</Button>
            </Box>
          )}
        </Paper>

        <Paper variant="outlined" sx={{ flexGrow: 1, position: "relative", height: "72vh" }}>
          {busy && <Box sx={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", zIndex: 2 }}><CircularProgress /></Box>}
          {graph && graph.truncated && (
            <Chip size="small" color="warning" label="overview truncated — search or click to expand"
              sx={{ position: "absolute", top: 8, right: 8, zIndex: 2 }} />
          )}
          {option
            ? <ReactECharts ref={chartRef} option={option} style={{ height: "100%", width: "100%" }} notMerge />
            : <Box sx={{ display: "grid", placeItems: "center", height: "100%" }}><Typography color="text.secondary">No graph yet.</Typography></Box>}
        </Paper>
      </Stack>
    </Box>
  );
}
