// Shared chart helpers, engine-agnostic. Extracted from WidgetRenderer so both the
// renderer and the dashboard builder can reuse them.
import type { Widget } from "../../api/types";

export function fmtX(v: any): string {
  if (typeof v === "string" && /^\d{4}-\d{2}-\d{2}T/.test(v)) {
    const d = new Date(v);
    return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}h`;
  }
  return String(v);
}

/** Long-format rows -> wide series keyed by the `series` column (for multi-series lines/bars). */
export function pivot(rows: any[], x: string, series: string, y: string) {
  const map = new Map<string, any>();
  const keys = new Set<string>();
  for (const r of rows) {
    const xv = String(r[x]);
    const sv = String(r[series]);
    keys.add(sv);
    if (!map.has(xv)) map.set(xv, { [x]: r[x] });
    map.get(xv)[sv] = r[y];
  }
  return { data: Array.from(map.values()), seriesKeys: Array.from(keys) };
}

/**
 * Resolve the visual mapping for a widget. Manual `viz` fields win; anything missing is
 * derived from the query (x = first group-by/column, series = second group-by,
 * y/value = first aggregation alias / second column) so a widget renders immediately
 * after picking table + aggregation + group-by, with zero extra typing.
 */
export function effectiveViz(widget: Widget): Record<string, any> {
  const viz = widget.viz || {};
  const aggs: any[] = widget.query?.aggregations ?? [];
  const groupBy: string[] = widget.query?.groupBy ?? [];
  const cols: string[] = widget.query?.columns ?? [];
  const firstAgg = aggs.find((a) => a?.as)?.as;

  return {
    ...viz,
    value: viz.value || firstAgg || "value",
    x: viz.x || groupBy[0] || cols[0],
    y: viz.y || firstAgg || cols[1],
    series: viz.series ?? (groupBy.length > 1 ? groupBy[1] : undefined),
  };
}

/** Strip incomplete editor state so the live preview never sends an invalid query mid-edit. */
export function sanitizeQuery(query: Record<string, any>): Record<string, any> {
  const aggs = (query.aggregations ?? []).filter(
    (a: any) => a?.fn && a?.as && (a.col || a.fn === "count"),
  );
  const sort = (query.sort ?? []).filter((s: any) => s?.col);
  return { ...query, aggregations: aggs, sort };
}

export const CHART_TYPES = [
  "line", "bar", "area", "pie", "scatter",
  "heatmap", "gauge", "radar", "funnel", "boxplot", "treemap", "sunburst",
] as const;
