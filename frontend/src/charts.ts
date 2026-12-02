import { BarChart, LineChart, ScatterChart } from "echarts/charts";
import { GridComponent, LegendComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { SVGRenderer } from "echarts/renderers";

import { escapeHtml } from "./format";

echarts.use([BarChart, LineChart, ScatterChart, GridComponent, LegendComponent, TooltipComponent, SVGRenderer]);

type Chart = echarts.ECharts;

const live: Chart[] = [];

/** Charts are rebuilt on every render, so the previous instances must be released first. */
export function disposeCharts(): void {
  while (live.length) live.pop()?.dispose();
}

window.addEventListener("resize", () => live.forEach((chart) => chart.resize()));

function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

interface Theme {
  surface: string; ink: string; muted: string; grid: string; axis: string;
  s1: string; s2: string; s3: string; s1Soft: string;
  good: string; bad: string; cut: string; hold: string; hike: string;
}

function theme(): Theme {
  return {
    surface: token("--surface"), ink: token("--text"), muted: token("--text-2"),
    grid: token("--grid"), axis: token("--axis"),
    s1: token("--series-1"), s2: token("--series-2"), s3: token("--series-3"), s1Soft: token("--series-1-soft"),
    good: token("--good"), bad: token("--bad"),
    cut: token("--cut"), hold: token("--hold"), hike: token("--hike"),
  };
}

function mount(el: HTMLElement | null, option: echarts.EChartsCoreOption): Chart | null {
  if (!el) return null;
  const chart = echarts.init(el, undefined, { renderer: "svg" });
  chart.setOption(option);
  live.push(chart);
  return chart;
}

function baseTooltip(t: Theme): Record<string, unknown> {
  return {
    backgroundColor: t.surface,
    borderColor: t.grid,
    borderWidth: 1,
    padding: [8, 10],
    textStyle: { color: t.ink, fontSize: 12, fontFamily: "inherit" },
    extraCssText: "box-shadow: 0 6px 20px rgba(15,23,42,.12); border-radius: 8px;",
  };
}

function categoryAxis(t: Theme, data: string[], every?: number): Record<string, unknown> {
  return {
    type: "category",
    data,
    boundaryGap: false,
    axisLine: { lineStyle: { color: t.axis } },
    axisTick: { show: false },
    axisLabel: {
      color: t.muted, fontSize: 11, hideOverlap: true,
      ...(every ? { interval: every - 1 } : {}),
    },
  };
}

function valueAxis(t: Theme, fmt: (v: number) => string, extra: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    type: "value",
    scale: true,
    axisLine: { show: false },
    axisTick: { show: false },
    splitLine: { lineStyle: { color: t.grid } },
    axisLabel: { color: t.muted, fontSize: 11, formatter: fmt },
    ...extra,
  };
}

function row(color: string, label: string, value: string): string {
  return `<div style="display:flex;align-items:center;gap:8px;margin-top:3px">
    <span style="width:12px;height:2px;border-radius:1px;background:${color};flex:none"></span>
    <b style="font-variant-numeric:tabular-nums">${escapeHtml(value)}</b>
    <span style="opacity:.7">${escapeHtml(label)}</span></div>`;
}

export interface LineSeries {
  name: string;
  values: Array<number | null>;
  step?: boolean;
}

/** One measure over meetings. Multiple series must share the unit: there is a single y-axis. */
export function lineChart(
  el: HTMLElement | null, labels: string[], series: LineSeries[], fmt: (v: number) => string,
): void {
  const t = theme();
  const colors = [t.s1, t.s2, t.s3];
  mount(el, {
    animation: false,
    color: colors,
    grid: { left: 8, right: 16, top: series.length > 1 ? 34 : 14, bottom: 4, containLabel: true },
    legend: series.length > 1
      ? { top: 0, left: 0, icon: "roundRect", itemWidth: 14, itemHeight: 3, textStyle: { color: t.muted, fontSize: 12 } }
      : undefined,
    tooltip: {
      ...baseTooltip(t),
      trigger: "axis",
      axisPointer: { type: "line", lineStyle: { color: t.axis, width: 1 } },
      formatter: (params: Array<{ dataIndex: number; seriesIndex: number; value: number | null }>) => {
        if (!params.length) return "";
        const head = `<div style="opacity:.7">${escapeHtml(labels[params[0].dataIndex])}</div>`;
        return head + params.map((p) => row(
          colors[p.seriesIndex % colors.length], series[p.seriesIndex].name,
          p.value === null || p.value === undefined ? "n/a" : fmt(p.value),
        )).join("");
      },
    },
    xAxis: categoryAxis(t, labels),
    yAxis: valueAxis(t, fmt),
    series: series.map((s) => ({
      name: s.name, type: "line", data: s.values, step: s.step ? "end" : false,
      showSymbol: false, connectNulls: false, lineStyle: { width: 2 }, emphasis: { disabled: true },
    })),
  });
}

export interface BarDatum {
  label: string;
  value: number;
  highlight: boolean;
}

/** Horizontal ranking of one metric; emphasis (not hue) separates the AI model from baselines. */
export function barChart(el: HTMLElement | null, data: BarDatum[], fmt: (v: number) => string, max?: number): void {
  const t = theme();
  const rows = [...data].reverse();
  mount(el, {
    animation: false,
    grid: { left: 8, right: 56, top: 6, bottom: 4, containLabel: true },
    tooltip: {
      ...baseTooltip(t),
      trigger: "item",
      formatter: (p: { dataIndex: number }) =>
        `<b>${escapeHtml(fmt(rows[p.dataIndex].value))}</b> <span style="opacity:.7">${escapeHtml(rows[p.dataIndex].label)}</span>`,
    },
    xAxis: valueAxis(t, fmt, { scale: false, min: 0, max }),
    yAxis: {
      type: "category", data: rows.map((d) => d.label),
      axisLine: { lineStyle: { color: t.axis } }, axisTick: { show: false },
      axisLabel: { color: t.ink, fontSize: 12 },
    },
    series: [{
      type: "bar", barWidth: 18,
      data: rows.map((d) => ({
        value: d.value,
        itemStyle: { color: d.highlight ? t.s1 : t.s1Soft, borderRadius: [0, 4, 4, 0] },
      })),
      label: {
        show: true, position: "right", color: t.ink, fontSize: 12,
        formatter: (p: { value: number }) => fmt(p.value),
      },
      emphasis: { itemStyle: { opacity: 0.85 } },
    }],
  });
}

export interface TimelineDatum {
  meetingId: string;
  label: string;
  rate: number;
  correct: boolean | null;
  tooltip: string[];
}

/** Policy-rate path with the selected model's hit or miss marked on every meeting it predicted. */
export function timelineChart(
  el: HTMLElement | null, data: TimelineDatum[], rateLabel: string, onSelect: (meetingId: string) => void,
): void {
  const t = theme();
  const labels = data.map((d) => d.label);
  const marks = (wanted: boolean): Array<[number, number]> =>
    data.flatMap((d, i) => (d.correct === wanted ? [[i, d.rate] as [number, number]] : []));
  const chart = mount(el, {
    animation: false,
    grid: { left: 8, right: 16, top: 34, bottom: 4, containLabel: true },
    legend: {
      top: 0, left: 0, itemWidth: 12, itemHeight: 10, textStyle: { color: t.muted, fontSize: 12 },
      data: [
        { name: rateLabel, icon: "roundRect" },
        { name: "Correct call", icon: "circle" },
        { name: "Incorrect call", icon: "diamond" },
      ],
    },
    tooltip: {
      ...baseTooltip(t),
      trigger: "axis",
      axisPointer: { type: "line", lineStyle: { color: t.axis, width: 1 } },
      formatter: (params: Array<{ dataIndex?: number; value: unknown }>) => {
        const first = params[0];
        if (!first) return "";
        const index = typeof first.dataIndex === "number" && Array.isArray(first.value)
          ? Number((first.value as number[])[0]) : first.dataIndex ?? 0;
        const datum = data[index];
        if (!datum) return "";
        return `<div style="opacity:.7">${escapeHtml(datum.label)} · ${escapeHtml(datum.meetingId)}</div>`
          + datum.tooltip.map((line) => `<div style="margin-top:3px">${escapeHtml(line)}</div>`).join("");
      },
    },
    xAxis: categoryAxis(t, labels),
    yAxis: valueAxis(t, (v) => `${v.toFixed(2)}%`),
    series: [
      {
        name: rateLabel, type: "line", step: "end", data: data.map((d) => d.rate), showSymbol: false,
        lineStyle: { width: 2, color: t.muted }, itemStyle: { color: t.muted }, emphasis: { disabled: true },
      },
      {
        name: "Correct call", type: "scatter", data: marks(true), symbol: "circle", symbolSize: 9,
        itemStyle: { color: t.good, borderColor: t.surface, borderWidth: 2 },
      },
      {
        name: "Incorrect call", type: "scatter", data: marks(false), symbol: "diamond", symbolSize: 11,
        itemStyle: { color: t.bad, borderColor: t.surface, borderWidth: 2 },
      },
    ],
  });
  chart?.getZr().on("click", (event: { offsetX: number; offsetY: number }) => {
    const [index] = chart.convertFromPixel({ seriesIndex: 0 }, [event.offsetX, event.offsetY]) as number[];
    const datum = data[Math.round(index)];
    if (datum) onSelect(datum.meetingId);
  });
}

export interface CalibrationBucket {
  label: string;
  expected: number;
  observed: number;
  count: number;
}

/** Stated confidence against realised hit rate; both live on the same 0–100% axis. */
export function calibrationChart(el: HTMLElement | null, buckets: CalibrationBucket[]): void {
  const t = theme();
  const pct = (v: number): string => `${Math.round(v * 100)}%`;
  mount(el, {
    animation: false,
    grid: { left: 8, right: 16, top: 34, bottom: 4, containLabel: true },
    legend: {
      top: 0, left: 0, itemWidth: 14, itemHeight: 8, textStyle: { color: t.muted, fontSize: 12 },
      data: [{ name: "Observed hit rate", icon: "roundRect" }, { name: "Stated confidence", icon: "circle" }],
    },
    tooltip: {
      ...baseTooltip(t),
      trigger: "axis",
      axisPointer: { type: "shadow", shadowStyle: { color: t.grid, opacity: 0.4 } },
      formatter: (params: Array<{ dataIndex: number }>) => {
        const bucket = buckets[params[0]?.dataIndex ?? 0];
        return `<div style="opacity:.7">Confidence ${escapeHtml(bucket.label)} · ${bucket.count} calls</div>`
          + row(t.s1, "observed hit rate", pct(bucket.observed))
          + row(t.s2, "mean stated confidence", pct(bucket.expected));
      },
    },
    xAxis: { ...categoryAxis(t, buckets.map((b) => b.label)), boundaryGap: true },
    yAxis: valueAxis(t, pct, { scale: false, min: 0, max: 1 }),
    series: [
      {
        name: "Observed hit rate", type: "bar", barMaxWidth: 34, data: buckets.map((b) => b.observed),
        itemStyle: { color: t.s1, borderRadius: [4, 4, 0, 0] },
        label: { show: true, position: "top", color: t.ink, fontSize: 11, formatter: (p: { value: number }) => pct(p.value) },
      },
      {
        name: "Stated confidence", type: "scatter", data: buckets.map((b) => b.expected), symbol: "circle",
        symbolSize: 10, itemStyle: { color: t.s2, borderColor: t.surface, borderWidth: 2 }, z: 3,
      },
    ],
  });
}
