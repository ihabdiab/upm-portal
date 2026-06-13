import { Suspense, lazy, useEffect, useState } from "react";
import {
  Alert,
  Box,
  Card,
  CardContent,
  Chip,
  CircularProgress,
  Dialog,
  DialogContent,
  DialogTitle,
  IconButton,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  Tooltip,
  Typography,
} from "@mui/material";
import InfoOutlinedIcon from "@mui/icons-material/InfoOutlined";
import ReactECharts from "echarts-for-react";
import { api } from "../api/client";
import type { QueryResponse, Widget } from "../api/types";
import { buildEChartsOption } from "./charts/echartsOption";
import { effectiveViz, sanitizeQuery } from "./charts/util";
import FreshnessBadge from "./FreshnessBadge";

// Re-export so existing importers (DashboardBuilderPage) keep working.
export { effectiveViz, sanitizeQuery } from "./charts/util";

// MapWidget pulls in deck.gl + maplibre; load it only when a map widget is rendered.
const MapWidget = lazy(() => import("./charts/MapWidget"));

export default function WidgetRenderer({ widget, height }: { widget: Widget; height: number }) {
  const [resp, setResp] = useState<QueryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [infoOpen, setInfoOpen] = useState(false);

  const query = sanitizeQuery({ ...widget.query, table: widget.source.table });

  useEffect(() => {
    let active = true;
    setResp(null);
    setError(null);
    api
      .post<QueryResponse>("/query", { ...query, include_sql: true })
      .then(({ data }) => active && setResp(data))
      .catch((e) => active && setError(e?.response?.data?.detail || e.message));
    return () => {
      active = false;
    };
  }, [JSON.stringify(query)]);

  const chartHeight = Math.max(120, height - 86);

  return (
    <Card
      variant="outlined"
      sx={{ height: "100%", display: "flex", flexDirection: "column", overflow: "hidden" }}
    >
      <CardContent sx={{ pb: 1, flexGrow: 1, display: "flex", flexDirection: "column", minWidth: 0 }}>
        <Stack direction="row" alignItems="center" spacing={0.5} sx={{ mb: 1, minWidth: 0 }}>
          <Tooltip title={widget.title} enterDelay={500}>
            <Typography
              variant="subtitle2"
              fontWeight={700}
              sx={{ flexGrow: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
            >
              {widget.title}
            </Typography>
          </Tooltip>
          {resp && <FreshnessBadge compact dataAsOf={resp.data_as_of} stale={resp.stale} />}
          <Tooltip title="View the query behind this widget">
            <IconButton size="small" onClick={() => setInfoOpen(true)} sx={{ p: 0.25 }}>
              <InfoOutlinedIcon sx={{ fontSize: 16 }} />
            </IconButton>
          </Tooltip>
        </Stack>

        {error && <Alert severity="error">{error}</Alert>}
        {!resp && !error && (
          <Box sx={{ display: "grid", placeItems: "center", flexGrow: 1 }}>
            <CircularProgress size={24} />
          </Box>
        )}
        {resp && !error && (
          <Box sx={{ flexGrow: 1, minWidth: 0 }}>
            {resp.rows.length === 0 ? (
              <Box sx={{ display: "grid", placeItems: "center", height: chartHeight }}>
                <Typography variant="body2" color="text.secondary">
                  No data for this query.
                </Typography>
              </Box>
            ) : (
              renderBody(widget, resp.rows, chartHeight)
            )}
          </Box>
        )}
      </CardContent>

      <Dialog open={infoOpen} onClose={() => setInfoOpen(false)} maxWidth="md" fullWidth>
        <DialogTitle sx={{ pb: 1 }}>{widget.title || "Widget query"}</DialogTitle>
        <DialogContent>
          <Stack spacing={2}>
            <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
              <Chip size="small" label={`table: ${widget.source.table}`} />
              {resp && <Chip size="small" label={`version: v${resp.table_version}`} />}
              {resp && (
                <Chip
                  size="small"
                  color={resp.stale ? "warning" : "success"}
                  variant="outlined"
                  label={`data as of ${resp.data_as_of ? new Date(resp.data_as_of).toLocaleString() : "—"}`}
                />
              )}
              {resp && <Chip size="small" variant="outlined" label={resp.cached ? "cached" : "live"} />}
            </Stack>
            {resp?.sql && (
              <Box>
                <Typography variant="subtitle2" gutterBottom>Executed SQL (parameterized)</Typography>
                <Box component="pre" sx={{ m: 0, p: 1.5, borderRadius: 2, bgcolor: "grey.900", color: "grey.100", fontSize: 13, overflow: "auto", whiteSpace: "pre-wrap" }}>
                  {resp.sql}
                </Box>
              </Box>
            )}
            <Box>
              <Typography variant="subtitle2" gutterBottom>Structured query</Typography>
              <Box component="pre" sx={{ m: 0, p: 1.5, borderRadius: 2, bgcolor: "grey.100", fontSize: 12.5, overflow: "auto", maxHeight: 280 }}>
                {JSON.stringify(query, null, 2)}
              </Box>
            </Box>
          </Stack>
        </DialogContent>
      </Dialog>
    </Card>
  );
}

function renderBody(widget: Widget, rows: any[], h: number) {
  const viz = effectiveViz(widget);

  if (widget.type === "kpi") {
    const value = rows.length ? rows[0][viz.value] : null;
    const n = typeof value === "number" ? value : Number(value);
    const text = isNaN(n) ? "—" : n.toLocaleString(undefined, { maximumFractionDigits: viz.precision ?? 2 });
    return (
      <Box sx={{ display: "grid", placeItems: "center", height: h }}>
        <Box sx={{ textAlign: "center" }}>
          <Typography variant="h3" color="primary" sx={{ fontWeight: 700, lineHeight: 1.1 }}>{text}</Typography>
          {viz.unit && <Typography variant="body2" color="text.secondary">{viz.unit}</Typography>}
        </Box>
      </Box>
    );
  }

  if (widget.type === "table") {
    const cols = rows.length ? Object.keys(rows[0]) : [];
    return (
      <Box sx={{ maxHeight: h, overflow: "auto" }}>
        <Table size="small" stickyHeader>
          <TableHead>
            <TableRow>{cols.map((c) => <TableCell key={c} sx={{ fontWeight: 700 }}>{c}</TableCell>)}</TableRow>
          </TableHead>
          <TableBody>
            {rows.slice(0, 200).map((r, i) => (
              <TableRow key={i} hover>{cols.map((c) => <TableCell key={c}>{String(r[c] ?? "")}</TableCell>)}</TableRow>
            ))}
          </TableBody>
        </Table>
      </Box>
    );
  }

  if (widget.type === "map") {
    return (
      <Suspense fallback={<Box sx={{ display: "grid", placeItems: "center", height: h }}><CircularProgress size={24} /></Box>}>
        <MapWidget widget={widget} rows={rows} height={h} viz={viz} />
      </Suspense>
    );
  }

  // All other types render through ECharts.
  return (
    <ReactECharts
      option={buildEChartsOption(widget, rows, viz)}
      notMerge
      lazyUpdate
      style={{ height: h, width: "100%" }}
      opts={{ renderer: "canvas" }}
    />
  );
}
