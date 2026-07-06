import { useEffect, useState } from "react";
import { Box, Button, CircularProgress, Divider, Stack, Table, TableBody, TableCell, TableHead, TableRow, Typography } from "@mui/material";
import PrintIcon from "@mui/icons-material/Print";
import { api } from "../api/client";
import type { TableSummary } from "../api/types";

interface Finding {
  table: string; metric: string; dimension: string;
  top: { key: string; value: number; direction: string; score: number }; count: number;
}
interface Briefing { headline: string; lines: string[]; stale: string[]; failures: any[]; findings: Finding[] }

/**
 * A clean, boardroom-ready one-pager of the operational briefing — rendered WITHOUT the app
 * chrome (see App.tsx route), print-styled, and auto-opens the print dialog so a C-level can
 * "Save as PDF" in one click.
 */
export default function BriefingPrintPage() {
  const [brief, setBrief] = useState<Briefing | null>(null);
  const [tables, setTables] = useState<TableSummary[]>([]);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    Promise.all([
      api.get<Briefing>("/insights/briefing").then((r) => r.data).catch(() => null),
      api.get<TableSummary[]>("/catalog/tables").then((r) => r.data).catch(() => []),
    ]).then(([b, t]) => { setBrief(b); setTables(t); setReady(true); });
  }, []);

  useEffect(() => {
    if (ready) { const id = setTimeout(() => window.print(), 400); return () => clearTimeout(id); }
  }, [ready]);

  if (!ready) return <Box sx={{ display: "grid", placeItems: "center", height: "100vh" }}><CircularProgress /></Box>;

  const today = new Date().toLocaleDateString(undefined, { weekday: "long", year: "numeric", month: "long", day: "numeric" });
  const stale = tables.filter((t) => t.stale).length;
  const anomalies = (brief?.findings ?? []).reduce((n, f) => n + (f.count || 0), 0);

  const kpis = [
    { label: "Data tables", value: tables.length },
    { label: "Fresh / total", value: `${tables.length - stale}/${tables.length}` },
    { label: "Active anomalies", value: anomalies },
    { label: "Job failures (24h)", value: brief?.failures.length ?? 0 },
  ];

  return (
    <Box sx={{
      maxWidth: 820, mx: "auto", p: { xs: 3, print: 0 }, bgcolor: "#fff", color: "#111",
      "@media print": { p: 0 },
    }}>
      <style>{`@media print { .no-print { display: none !important; } @page { size: A4; margin: 18mm; } body { background: #fff; } }`}</style>

      <Stack direction="row" alignItems="center" sx={{ mb: 1 }}>
        <Box sx={{ flexGrow: 1 }}>
          <Typography variant="h4" sx={{ fontWeight: 800 }}>UPM — Operational Brief</Typography>
          <Typography variant="subtitle1" color="text.secondary">{today}</Typography>
        </Box>
        <Button className="no-print" variant="contained" startIcon={<PrintIcon />} onClick={() => window.print()}>
          Print / Save as PDF
        </Button>
      </Stack>
      <Divider sx={{ mb: 2, borderColor: "#111" }} />

      {/* Headline KPI row */}
      <Stack direction="row" spacing={2} sx={{ mb: 3 }}>
        {kpis.map((k) => (
          <Box key={k.label} sx={{ flex: 1, border: "1px solid #ccc", borderRadius: 1, p: 1.5, textAlign: "center" }}>
            <Typography variant="h3" sx={{ fontWeight: 800, lineHeight: 1 }}>{k.value}</Typography>
            <Typography variant="caption" color="text.secondary">{k.label}</Typography>
          </Box>
        ))}
      </Stack>

      <Typography variant="h6" sx={{ fontWeight: 700, mb: 0.5 }}>Summary</Typography>
      <Stack spacing={0.5} sx={{ mb: 3 }}>
        {(brief?.lines ?? ["No briefing available."]).map((l, i) => (
          <Typography key={i} variant="body2" sx={{ fontWeight: i === 0 ? 600 : 400 }}>{l}</Typography>
        ))}
      </Stack>

      {!!(brief?.findings.length) && (
        <>
          <Typography variant="h6" sx={{ fontWeight: 700, mb: 0.5 }}>Anomalies</Typography>
          <Table size="small" sx={{ mb: 3 }}>
            <TableHead><TableRow>
              {["Table", "Dimension", "Value", "Metric", "Direction", "z-score", "#"].map((h) => (
                <TableCell key={h} sx={{ fontWeight: 700 }}>{h}</TableCell>
              ))}
            </TableRow></TableHead>
            <TableBody>
              {brief!.findings.map((f, i) => (
                <TableRow key={i}>
                  <TableCell>{f.table}</TableCell>
                  <TableCell>{f.dimension}</TableCell>
                  <TableCell>{f.top.key}</TableCell>
                  <TableCell>{f.metric}</TableCell>
                  <TableCell>{f.top.direction}</TableCell>
                  <TableCell>{f.top.score}</TableCell>
                  <TableCell>{f.count}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </>
      )}

      <Typography variant="h6" sx={{ fontWeight: 700, mb: 0.5 }}>Data freshness</Typography>
      <Table size="small">
        <TableHead><TableRow>
          {["Table", "Rows", "Last load", "Status"].map((h) => <TableCell key={h} sx={{ fontWeight: 700 }}>{h}</TableCell>)}
        </TableRow></TableHead>
        <TableBody>
          {[...tables].sort((a, b) => b.row_count - a.row_count).map((t) => (
            <TableRow key={t.table_name}>
              <TableCell>{t.table_name}</TableCell>
              <TableCell>{t.row_count.toLocaleString()}</TableCell>
              <TableCell>{t.last_load_succeeded_at ? new Date(t.last_load_succeeded_at).toLocaleString() : "never"}</TableCell>
              <TableCell>{t.last_load_status === "failed" ? "FAILED" : t.stale ? "stale" : "fresh"}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>

      <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 3 }}>
        Generated by UPM · {new Date().toLocaleString()}
      </Typography>
    </Box>
  );
}
