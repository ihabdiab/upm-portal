// Builds an Apache ECharts `option` from a widget + query rows. One builder per chart
// type. Pure + defensive: missing viz fields yield an empty-ish option rather than throwing.
import type { Widget } from "../../api/types";
import { SERIES_COLORS } from "../../theme";
import { fmtX, pivot } from "./util";

type Opt = Record<string, any>;

const num = (v: any) => (typeof v === "number" ? v : Number(v));
const axisLabel = { axisLabel: { formatter: (v: any) => fmtX(v), hideOverlap: true } };
const baseGrid = { left: 48, right: 16, top: 28, bottom: 36, containLabel: true };
const tooltipAxis = { tooltip: { trigger: "axis" } };
const tooltipItem = { tooltip: { trigger: "item" } };

function quantile(sorted: number[], q: number): number {
  const pos = (sorted.length - 1) * q;
  const base = Math.floor(pos);
  const rest = pos - base;
  return sorted[base + 1] !== undefined
    ? sorted[base] + rest * (sorted[base + 1] - sorted[base])
    : sorted[base];
}

function cartesian(widget: Widget, rows: any[], viz: Opt): Opt {
  const { x, y, series } = viz;
  const isArea = widget.type === "area";
  const stack = viz.stack ? "total" : undefined;
  const mk = (name: string, data: any[]) => ({
    name,
    type: widget.type === "bar" ? "bar" : "line",
    stack,
    smooth: widget.type !== "bar",
    showSymbol: false,
    areaStyle: isArea ? { opacity: 0.2 } : undefined,
    barMaxWidth: 40,
    data,
  });

  if (series) {
    const { data, seriesKeys } = pivot(rows, x, series, y);
    return {
      color: SERIES_COLORS,
      ...tooltipAxis,
      legend: { type: "scroll", bottom: 0 },
      grid: { ...baseGrid, bottom: 48 },
      xAxis: { type: "category", data: data.map((d) => d[x]), ...axisLabel },
      yAxis: { type: "value" },
      series: seriesKeys.map((k) => mk(k, data.map((d) => num(d[k])))),
    };
  }
  return {
    color: SERIES_COLORS,
    ...tooltipAxis,
    grid: baseGrid,
    xAxis: { type: "category", data: rows.map((r) => r[x]), ...axisLabel },
    yAxis: { type: "value" },
    series: [mk(y, rows.map((r) => num(r[y])))],
  };
}

function pie(rows: any[], viz: Opt): Opt {
  return {
    color: SERIES_COLORS,
    ...tooltipItem,
    legend: { type: "scroll", bottom: 0 },
    series: [{
      type: "pie",
      radius: viz.donut ? ["42%", "70%"] : "68%",
      data: rows.map((r) => ({ name: String(r[viz.x]), value: num(r[viz.y]) })),
      label: { formatter: "{b}: {d}%" },
    }],
  };
}

function scatter(rows: any[], viz: Opt): Opt {
  return {
    color: SERIES_COLORS,
    tooltip: { trigger: "item", formatter: (p: any) => `${viz.x}: ${p.value[0]}<br/>${viz.y}: ${p.value[1]}` },
    grid: baseGrid,
    xAxis: { type: "value", name: viz.x, scale: true },
    yAxis: { type: "value", name: viz.y, scale: true },
    series: [{ type: "scatter", symbolSize: 8, data: rows.map((r) => [num(r[viz.x]), num(r[viz.y])]) }],
  };
}

function heatmap(rows: any[], viz: Opt): Opt {
  const yKey = viz.y || viz.series;
  const xCats = [...new Set(rows.map((r) => String(r[viz.x])))];
  const yCats = [...new Set(rows.map((r) => String(r[yKey])))];
  const vals = rows.map((r) => num(r[viz.value]));
  const data = rows.map((r) => [
    xCats.indexOf(String(r[viz.x])), yCats.indexOf(String(r[yKey])), num(r[viz.value]),
  ]);
  return {
    tooltip: { position: "top" },
    grid: { ...baseGrid, bottom: 60 },
    xAxis: { type: "category", data: xCats, splitArea: { show: true }, ...axisLabel },
    yAxis: { type: "category", data: yCats, splitArea: { show: true } },
    visualMap: {
      min: Math.min(0, ...vals), max: Math.max(1, ...vals), calculable: true,
      orient: "horizontal", left: "center", bottom: 0,
      inRange: { color: ["#e6ecff", "#4355b9", "#1a237e"] },
    },
    series: [{ type: "heatmap", data, label: { show: false } }],
  };
}

function gauge(rows: any[], viz: Opt): Opt {
  const value = rows.length ? num(rows[0][viz.value]) : 0;
  const max = viz.max ?? Math.max(100, Math.ceil(value * 1.4));
  return {
    series: [{
      type: "gauge", min: viz.min ?? 0, max,
      progress: { show: true, width: 14 },
      axisLine: { lineStyle: { width: 14 } },
      detail: { valueAnimation: true, formatter: `{value}${viz.unit ? " " + viz.unit : ""}`, fontSize: 22 },
      data: [{ value: Number.isFinite(value) ? Math.round(value * 100) / 100 : 0 }],
    }],
  };
}

function radar(rows: any[], viz: Opt): Opt {
  const indicators = rows.map((r) => ({ name: String(r[viz.x]), max: undefined }));
  const max = Math.max(1, ...rows.map((r) => num(r[viz.y])));
  return {
    color: SERIES_COLORS,
    tooltip: {},
    radar: { indicator: indicators.map((i) => ({ ...i, max })), radius: "62%" },
    series: [{ type: "radar", data: [{ value: rows.map((r) => num(r[viz.y])), name: viz.y }] }],
  };
}

function funnel(rows: any[], viz: Opt): Opt {
  return {
    color: SERIES_COLORS,
    ...tooltipItem,
    legend: { type: "scroll", bottom: 0 },
    series: [{
      type: "funnel", left: "10%", right: "10%", top: 16, bottom: 40,
      label: { formatter: "{b}: {c}" },
      data: rows.map((r) => ({ name: String(r[viz.x]), value: num(r[viz.y]) })),
    }],
  };
}

function boxplot(rows: any[], viz: Opt): Opt {
  // Computes box stats per category from RAW rows (pairs well with raw-column mode).
  const groups = new Map<string, number[]>();
  for (const r of rows) {
    const k = String(r[viz.x]);
    const v = num(r[viz.y]);
    if (!Number.isFinite(v)) continue;
    (groups.get(k) ?? groups.set(k, []).get(k)!).push(v);
  }
  const cats: string[] = [];
  const boxes: number[][] = [];
  for (const [k, arr] of groups) {
    arr.sort((a, b) => a - b);
    cats.push(k);
    boxes.push([arr[0], quantile(arr, 0.25), quantile(arr, 0.5), quantile(arr, 0.75), arr[arr.length - 1]]);
  }
  return {
    color: SERIES_COLORS,
    tooltip: { trigger: "item" },
    grid: baseGrid,
    xAxis: { type: "category", data: cats, ...axisLabel },
    yAxis: { type: "value" },
    series: [{ type: "boxplot", data: boxes }],
  };
}

function treemap(rows: any[], viz: Opt): Opt {
  return {
    ...tooltipItem,
    series: [{
      type: "treemap", roam: false, nodeClick: false,
      data: rows.map((r, i) => ({
        name: String(r[viz.x]), value: num(r[viz.y]),
        itemStyle: { color: SERIES_COLORS[i % SERIES_COLORS.length] },
      })),
    }],
  };
}

function sunburst(rows: any[], viz: Opt): Opt {
  let data: any[];
  if (viz.series) {
    const parents = new Map<string, any>();
    for (const r of rows) {
      const p = String(r[viz.x]);
      const c = String(r[viz.series]);
      if (!parents.has(p)) parents.set(p, { name: p, children: [] });
      parents.get(p).children.push({ name: c, value: num(r[viz.y]) });
    }
    data = [...parents.values()];
  } else {
    data = rows.map((r) => ({ name: String(r[viz.x]), value: num(r[viz.y]) }));
  }
  return { color: SERIES_COLORS, ...tooltipItem, series: [{ type: "sunburst", radius: [0, "92%"], data }] };
}

export function buildEChartsOption(widget: Widget, rows: any[], viz: Record<string, any>): Opt {
  switch (widget.type) {
    case "pie": return pie(rows, viz);
    case "scatter": return scatter(rows, viz);
    case "heatmap": return heatmap(rows, viz);
    case "gauge": return gauge(rows, viz);
    case "radar": return radar(rows, viz);
    case "funnel": return funnel(rows, viz);
    case "boxplot": return boxplot(rows, viz);
    case "treemap": return treemap(rows, viz);
    case "sunburst": return sunburst(rows, viz);
    default: return cartesian(widget, rows, viz); // line / bar / area
  }
}
