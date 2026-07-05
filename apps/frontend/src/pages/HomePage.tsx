import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Alert, Box, Button, Card, CardActionArea, CardContent, Chip, CircularProgress, Divider,
  Grid, Paper, Snackbar, Stack, Typography,
} from "@mui/material";
import MenuBookOutlinedIcon from "@mui/icons-material/MenuBookOutlined";
import InsightsIcon from "@mui/icons-material/Insights";
import AutoAwesomeIcon from "@mui/icons-material/AutoAwesome";
import AddIcon from "@mui/icons-material/Add";
import ExploreOutlinedIcon from "@mui/icons-material/ExploreOutlined";
import PublicOutlinedIcon from "@mui/icons-material/PublicOutlined";
import HubOutlinedIcon from "@mui/icons-material/HubOutlined";
import TableViewOutlinedIcon from "@mui/icons-material/TableViewOutlined";
import DescriptionOutlinedIcon from "@mui/icons-material/DescriptionOutlined";
import ReactECharts from "echarts-for-react";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { TableSummary } from "../api/types";
import FreshnessBadge from "../components/FreshnessBadge";

interface Finding {
  table: string; metric: string; dimension: string;
  top: { key: string; value: number; direction: string; score: number };
  count: number;
}
interface Briefing {
  headline: string; lines: string[]; stale: string[]; failures: any[]; findings: Finding[];
}
interface GNode { id: string; type: string; label: string }
interface GEdge { src: string; dst: string; rel: string }
interface Graph { nodes: GNode[]; edges: GEdge[] }

const GRAPH_CATS = ["incident", "area", "site", "cell", "doc"];
const GRAPH_SIZE: Record<string, number> = { incident: 26, area: 22, site: 12, cell: 8, doc: 16 };

function miniGraphOption(g: Graph) {
  return {
    tooltip: { formatter: (p: any) => (p.dataType === "edge" ? p.data.rel : p.data.name) },
    series: [{
      type: "graph", layout: "force", roam: false, draggable: false,
      force: { repulsion: 90, edgeLength: 60, gravity: 0.12 },
      categories: GRAPH_CATS.map((c) => ({ name: c })),
      label: { show: false },
      lineStyle: { opacity: 0.4, curveness: 0.1, width: 1 },
      data: g.nodes.map((n) => ({
        id: n.id, name: n.label, category: Math.max(0, GRAPH_CATS.indexOf(n.type)),
        symbolSize: GRAPH_SIZE[n.type] ?? 8,
      })),
      links: g.edges.map((e) => ({ source: e.src, target: e.dst, rel: e.rel })),
    }],
  };
}

function KpiTile({ label, value, sub, color }: {
  label: string; value: string | number; sub?: string; color?: string;
}) {
  return (
    <Paper variant="outlined" sx={{ p: 2, height: "100%" }}>
      <Typography variant="caption" color="text.secondary" sx={{ textTransform: "uppercase", letterSpacing: 0.5 }}>
        {label}
      </Typography>
      <Typography variant="h3" sx={{ fontWeight: 700, lineHeight: 1.1, color: color ?? "text.primary" }}>
        {value}
      </Typography>
      {sub && <Typography variant="caption" color="text.secondary">{sub}</Typography>}
    </Paper>
  );
}

export default function HomePage() {
  const nav = useNavigate();
  const { me, has } = useAuth();
  const [tables, setTables] = useState<TableSummary[] | null>(null);
  const [brief, setBrief] = useState<Briefing | null>(null);
  const [graph, setGraph] = useState<Graph | null>(null);
  const [snack, setSnack] = useState<{ msg: string; sev: "success" | "error" } | null>(null);
  const [journaling, setJournaling] = useState(false);

  useEffect(() => {
    api.get<TableSummary[]>("/catalog/tables").then(({ data }) => setTables(data)).catch(() => setTables([]));
    api.get<Briefing>("/insights/briefing").then(({ data }) => setBrief(data)).catch(() => setBrief(null));
    api.get<Graph>("/graph/subgraph", { params: { max_nodes: 60 } }).then(({ data }) => setGraph(data)).catch(() => setGraph(null));
  }, []);

  function askAssistant(text: string) {
    // ChatPanel reads this on mount, starts a fresh chat, and sends it.
    localStorage.setItem("upm.ai.prefill", text);
    localStorage.removeItem("upm.ai.conversation");
    nav("/assistant");
  }

  async function writeJournal() {
    setJournaling(true);
    try {
      const { data } = await api.post("/insights/journal");
      setSnack({ msg: `Wrote briefing + ${data.count} incident note(s) to the vault.`, sev: "success" });
    } catch (e: any) {
      const detail = e?.response?.data?.detail;
      setSnack({ msg: typeof detail === "string" ? detail : "Journal write failed (is UPM_DOCS_DIR set?).", sev: "error" });
    } finally {
      setJournaling(false);
    }
  }

  const staleCount = useMemo(() => (tables ?? []).filter((t) => t.stale).length, [tables]);
  const anomalyCount = useMemo(
    () => (brief?.findings ?? []).reduce((n, f) => n + (f.count || 0), 0), [brief],
  );
  const topTables = useMemo(
    () => [...(tables ?? [])].sort((a, b) => b.row_count - a.row_count).slice(0, 6), [tables],
  );
  const graphOption = useMemo(() => (graph && graph.nodes.length ? miniGraphOption(graph) : null), [graph]);

  if (tables === null) {
    return <Box sx={{ display: "grid", placeItems: "center", height: "60vh" }}><CircularProgress /></Box>;
  }

  const firstName = (me?.user.full_name || me?.user.email || "").split(/[\s@]/)[0];

  return (
    <Box>
      <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 0.5 }}>
        <InsightsIcon color="primary" />
        <Typography variant="h4" sx={{ fontWeight: 700 }}>Command Center</Typography>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
        {firstName ? `Welcome back, ${firstName}. ` : ""}
        Your network at a glance — freshness, anomalies, and what the copilot noticed today.
      </Typography>

      {/* Headline KPI strip */}
      <Grid container spacing={2} sx={{ mb: 3 }}>
        <Grid item xs={6} md={3}>
          <KpiTile label="Data tables" value={tables.length} sub="registered & visible" />
        </Grid>
        <Grid item xs={6} md={3}>
          <KpiTile
            label="Freshness"
            value={`${tables.length - staleCount}/${tables.length}`}
            sub={staleCount ? `${staleCount} stale` : "all fresh"}
            color={staleCount ? "warning.main" : "success.main"}
          />
        </Grid>
        <Grid item xs={6} md={3}>
          <KpiTile
            label="Active anomalies"
            value={anomalyCount}
            sub={`${brief?.findings.length ?? 0} table(s) flagged`}
            color={anomalyCount ? "error.main" : "success.main"}
          />
        </Grid>
        <Grid item xs={6} md={3}>
          <KpiTile
            label="Job failures 24h"
            value={brief?.failures.length ?? 0}
            sub={(brief?.failures.length ?? 0) ? "needs attention" : "pipeline healthy"}
            color={(brief?.failures.length ?? 0) ? "error.main" : "success.main"}
          />
        </Grid>
      </Grid>

      <Grid container spacing={2}>
        {/* Today's briefing */}
        <Grid item xs={12} md={7}>
          <Card variant="outlined" sx={{ height: "100%" }}>
            <CardContent>
              <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
                <AutoAwesomeIcon fontSize="small" color="primary" />
                <Typography variant="subtitle1" sx={{ fontWeight: 700, flexGrow: 1 }}>Today's briefing</Typography>
                {has("job:author") && (
                  <Button size="small" startIcon={<MenuBookOutlinedIcon />} disabled={journaling}
                    onClick={writeJournal}>
                    Write to journal
                  </Button>
                )}
                <Button size="small" variant="contained" startIcon={<AutoAwesomeIcon />}
                  onClick={() => askAssistant(
                    `Here is today's operational briefing:\n${(brief?.lines ?? []).join("\n")}\n\nWalk me through what needs attention and why.`,
                  )}>
                  Discuss with assistant
                </Button>
              </Stack>
              {brief ? (
                <Stack spacing={0.75}>
                  {brief.lines.map((l, i) => (
                    <Typography key={i} variant="body2" sx={{ fontWeight: i === 0 ? 600 : 400 }}>{l}</Typography>
                  ))}
                </Stack>
              ) : (
                <Typography variant="body2" color="text.secondary">Briefing unavailable.</Typography>
              )}

              {!!(brief?.findings.length) && (
                <>
                  <Divider sx={{ my: 1.5 }} />
                  <Typography variant="caption" color="text.secondary">Top anomalies (click to investigate)</Typography>
                  <Stack direction="row" gap={0.75} flexWrap="wrap" sx={{ mt: 0.5 }}>
                    {brief.findings.map((f, i) => (
                      <Chip key={i} size="small" clickable
                        color={f.top.direction === "high" ? "error" : "warning"} variant="outlined"
                        label={`${f.table} · ${f.dimension}=${f.top.key} (z=${f.top.score})`}
                        onClick={() => askAssistant(
                          `Investigate this anomaly: in table "${f.table}", ${f.dimension}="${f.top.key}" is a ${f.top.direction} outlier on ${f.metric} (value ${Math.round(f.top.value)}, z=${f.top.score}). Profile it, run the numbers, and propose a chart.`,
                        )} />
                    ))}
                  </Stack>
                </>
              )}
            </CardContent>
          </Card>
        </Grid>

        {/* Knowledge teaser */}
        <Grid item xs={12} md={5}>
          <Card variant="outlined" sx={{ height: "100%" }}>
            <CardActionArea onClick={() => nav("/knowledge")} sx={{ height: "100%" }}>
              <CardContent sx={{ height: "100%" }}>
                <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
                  <HubOutlinedIcon fontSize="small" color="primary" />
                  <Typography variant="subtitle1" sx={{ fontWeight: 700, flexGrow: 1 }}>Knowledge graph</Typography>
                  <Typography variant="caption" color="text.secondary">explore →</Typography>
                </Stack>
                <Box sx={{ height: 240 }}>
                  {graphOption
                    ? <ReactECharts option={graphOption} style={{ height: "100%", width: "100%" }} notMerge />
                    : <Box sx={{ display: "grid", placeItems: "center", height: "100%" }}>
                        <Typography variant="body2" color="text.secondary">
                          Graph empty — build it from Knowledge or <code>upm kg-build</code>.
                        </Typography>
                      </Box>}
                </Box>
              </CardContent>
            </CardActionArea>
          </Card>
        </Grid>

        {/* Data pulse */}
        <Grid item xs={12}>
          <Typography variant="subtitle2" color="text.secondary" sx={{ mb: 1 }}>Data pulse</Typography>
          <Grid container spacing={2}>
            {topTables.map((t) => (
              <Grid item xs={12} sm={6} md={4} lg={2} key={t.table_name}>
                <Card variant="outlined">
                  <CardActionArea onClick={() => nav("/catalog")}>
                    <CardContent>
                      <Stack direction="row" alignItems="center" spacing={0.5} sx={{ mb: 0.5 }}>
                        <TableViewOutlinedIcon fontSize="small" color="action" />
                        <Typography variant="subtitle2" noWrap sx={{ flexGrow: 1 }}>{t.table_name}</Typography>
                      </Stack>
                      <Typography variant="h5" sx={{ fontWeight: 700 }}>{t.row_count.toLocaleString()}</Typography>
                      <Typography variant="caption" color="text.secondary">rows</Typography>
                      <Box sx={{ mt: 1 }}>
                        <FreshnessBadge dataAsOf={t.last_load_succeeded_at} stale={t.stale} status={t.last_load_status} compact />
                      </Box>
                    </CardContent>
                  </CardActionArea>
                </Card>
              </Grid>
            ))}
            {topTables.length === 0 && (
              <Grid item xs={12}>
                <Typography variant="body2" color="text.secondary">
                  No data yet. Run <code>upm demo</code> or ingest a table to get started.
                </Typography>
              </Grid>
            )}
          </Grid>
        </Grid>

        {/* Quick actions */}
        <Grid item xs={12}>
          <Divider sx={{ mb: 2 }} />
          <Stack direction="row" spacing={1.5} flexWrap="wrap" useFlexGap>
            <Button variant="outlined" startIcon={<AutoAwesomeIcon />} onClick={() => askAssistant("Brief me on the network right now.")}>
              Ask the assistant
            </Button>
            {has("dashboard:author") && (
              <Button variant="outlined" startIcon={<AddIcon />} onClick={() => nav("/dashboards/new")}>New dashboard</Button>
            )}
            {has("job:author") && (
              <Button variant="outlined" startIcon={<ExploreOutlinedIcon />} onClick={() => nav("/explore")}>Explore on map</Button>
            )}
            {has("job:author") && (
              <Button variant="outlined" startIcon={<PublicOutlinedIcon />} onClick={() => nav("/kepler")}>Open Kepler</Button>
            )}
            <Button variant="outlined" startIcon={<DescriptionOutlinedIcon />} onClick={() => window.open("/briefing/print", "_blank")}>
              Boardroom brief
            </Button>
          </Stack>
        </Grid>
      </Grid>

      <Snackbar open={!!snack} autoHideDuration={6000} onClose={() => setSnack(null)}
        anchorOrigin={{ vertical: "bottom", horizontal: "center" }}>
        {snack ? <Alert severity={snack.sev} onClose={() => setSnack(null)} variant="filled">{snack.msg}</Alert> : undefined}
      </Snackbar>
    </Box>
  );
}
