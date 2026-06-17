import { useEffect, useState } from "react";
import {
  Box, Button, Card, CardContent, Chip, CircularProgress, Grid, Stack, Table, TableBody,
  TableCell, TableHead, TableRow, Typography,
} from "@mui/material";
import RefreshIcon from "@mui/icons-material/Refresh";
import MonitorHeartOutlinedIcon from "@mui/icons-material/MonitorHeartOutlined";
import AutoAwesomeOutlinedIcon from "@mui/icons-material/AutoAwesomeOutlined";
import { api } from "../api/client";

interface Summary {
  mode: string; source_type: string; tables_total: number; stale_total: number; jobs_total: number;
  runs: any[]; tables: any[];
}

function Stat({ label, value, color }: { label: string; value: any; color?: string }) {
  return (
    <Card variant="outlined">
      <CardContent>
        <Typography variant="h4" sx={{ fontWeight: 700, color: color || "text.primary" }}>{value}</Typography>
        <Typography variant="body2" color="text.secondary">{label}</Typography>
      </CardContent>
    </Card>
  );
}

const fmt = (s?: string | null) => (s ? new Date(s).toLocaleString() : "—");

export default function SystemHealthPage() {
  const [data, setData] = useState<Summary | null>(null);
  const [brief, setBrief] = useState<{ lines: string[]; findings: any[] } | null>(null);
  const [loading, setLoading] = useState(false);

  function load() {
    setLoading(true);
    api.get<Summary>("/ops/summary").then(({ data }) => setData(data)).finally(() => setLoading(false));
    api.get("/insights/briefing").then(({ data }) => setBrief(data)).catch(() => {});
  }
  useEffect(() => {
    load();
    const t = setInterval(load, 15000); // live-ish
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!data) return <CircularProgress />;

  return (
    <Box>
      <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 2 }}>
        <MonitorHeartOutlinedIcon color="primary" />
        <Typography variant="h5">System Health</Typography>
        <Chip size="small" label={`mode: ${data.mode}`} />
        <Chip size="small" variant="outlined" label={`source: ${data.source_type}`} />
        <Box sx={{ flexGrow: 1 }} />
        <Button size="small" startIcon={<RefreshIcon />} onClick={load} disabled={loading}>Refresh</Button>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Live operational view. Prometheus scrapes the same data at <code>/api/metrics</code>
        (incl. the stale-table gauge) for Grafana + alerting.
      </Typography>

      <Grid container spacing={2} sx={{ mb: 3 }}>
        <Grid item xs={6} md={3}><Stat label="Tables" value={data.tables_total} /></Grid>
        <Grid item xs={6} md={3}>
          <Stat label="Stale tables" value={data.stale_total}
            color={data.stale_total ? "warning.main" : "success.main"} />
        </Grid>
        <Grid item xs={6} md={3}><Stat label="Jobs" value={data.jobs_total} /></Grid>
        <Grid item xs={6} md={3}>
          <Stat label="Recent failures" value={data.runs.filter((r) => r.status === "failed").length}
            color={data.runs.some((r) => r.status === "failed") ? "error.main" : "success.main"} />
        </Grid>
      </Grid>

      {brief && brief.lines?.length > 0 && (
        <Card variant="outlined" sx={{ mb: 3, borderColor: "primary.light" }}>
          <CardContent>
            <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 0.5 }}>
              <AutoAwesomeOutlinedIcon color="primary" fontSize="small" />
              <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>AI insights</Typography>
              <Chip size="small" variant="outlined" label={`${brief.findings?.length || 0} anomaly finding(s)`} />
            </Stack>
            <Stack spacing={0.25}>
              {brief.lines.map((l, i) => <Typography key={i} variant="body2">{l}</Typography>)}
            </Stack>
          </CardContent>
        </Card>
      )}

      <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>Tables & freshness</Typography>
      <Card variant="outlined" sx={{ mb: 3 }}>
        <Table size="small">
          <TableHead><TableRow>
            <TableCell sx={{ fontWeight: 700 }}>Table</TableCell>
            <TableCell align="right" sx={{ fontWeight: 700 }}>Rows</TableCell>
            <TableCell sx={{ fontWeight: 700 }}>Last loaded</TableCell>
            <TableCell sx={{ fontWeight: 700 }}>Freshness</TableCell>
          </TableRow></TableHead>
          <TableBody>
            {data.tables.map((t) => (
              <TableRow key={t.table} hover>
                <TableCell>{t.table}</TableCell>
                <TableCell align="right">{t.row_count?.toLocaleString?.() ?? t.row_count}</TableCell>
                <TableCell>{fmt(t.last_load_succeeded_at)}</TableCell>
                <TableCell>
                  <Chip size="small" color={t.stale ? "warning" : "success"}
                    variant={t.stale ? "filled" : "outlined"} label={t.stale ? "stale" : "fresh"} />
                </TableCell>
              </TableRow>
            ))}
            {data.tables.length === 0 && (
              <TableRow><TableCell colSpan={4}><Typography variant="body2" color="text.secondary">No tables yet.</Typography></TableCell></TableRow>
            )}
          </TableBody>
        </Table>
      </Card>

      <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>Recent job runs</Typography>
      <Card variant="outlined">
        <Table size="small">
          <TableHead><TableRow>
            <TableCell sx={{ fontWeight: 700 }}>Run</TableCell>
            <TableCell sx={{ fontWeight: 700 }}>Job</TableCell>
            <TableCell sx={{ fontWeight: 700 }}>Status</TableCell>
            <TableCell align="right" sx={{ fontWeight: 700 }}>Rows</TableCell>
            <TableCell align="right" sx={{ fontWeight: 700 }}>Duration</TableCell>
            <TableCell sx={{ fontWeight: 700 }}>Started</TableCell>
          </TableRow></TableHead>
          <TableBody>
            {data.runs.map((r) => (
              <TableRow key={r.id} hover>
                <TableCell>#{r.id}</TableCell>
                <TableCell>{r.job}</TableCell>
                <TableCell>
                  <Chip size="small"
                    color={r.status === "success" ? "success" : r.status === "failed" ? "error" : "warning"}
                    label={r.status} />
                </TableCell>
                <TableCell align="right">{r.rows_written}</TableCell>
                <TableCell align="right">{r.duration_s != null ? `${r.duration_s}s` : "—"}</TableCell>
                <TableCell>{fmt(r.started_at)}</TableCell>
              </TableRow>
            ))}
            {data.runs.length === 0 && (
              <TableRow><TableCell colSpan={6}><Typography variant="body2" color="text.secondary">No runs yet.</Typography></TableCell></TableRow>
            )}
          </TableBody>
        </Table>
      </Card>
    </Box>
  );
}
