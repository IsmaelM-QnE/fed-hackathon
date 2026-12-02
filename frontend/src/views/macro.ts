import { lineChart } from "../charts";
import {
  DIRECTIONS, directionBadge, escapeHtml, fmtDate, fmtFeature, fmtFeatureDelta, fmtMonth, sparkline,
} from "../format";
import { activeBank, selectedMeeting, state } from "../store";
import type { BankData, FeatureGroup, FeatureMeta, MeetingSummary } from "../types";

const GROUPS: Array<{ id: FeatureGroup; title: string; blurb: string }> = [
  { id: "inflation", title: "Inflation", blurb: "Price pressure against the 2% objective" },
  { id: "labour", title: "Labour market", blurb: "Slack and hiring momentum" },
  { id: "growth", title: "Growth", blurb: "Real activity" },
  { id: "financial", title: "Financial conditions", blurb: "Rates, curve, volatility and credit" },
  { id: "policy", title: "Policy stance", blurb: "Where the policy rate sits against the data" },
];

function value(meeting: MeetingSummary | undefined, key: string): number | null {
  const v = meeting?.derived_features[key];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function selectedFeature(data: BankData): FeatureMeta | undefined {
  const key = state.featureKey[data.info.code];
  return data.info.features.find((f) => f.key === key) ?? data.info.features[0];
}

function tile(data: BankData, meta: FeatureMeta, index: number, active: boolean): string {
  const now = value(data.meetings[index], meta.key);
  const before = index > 0 ? value(data.meetings[index - 1], meta.key) : null;
  const delta = now !== null && before !== null ? now - before : null;
  const history = data.meetings.slice(Math.max(0, index - 23), index + 1).map((m) => value(m, meta.key));
  return `
  <button class="tile${active ? " tile-active" : ""}" data-feature="${escapeHtml(meta.key)}" title="${escapeHtml(meta.description)}">
    <span class="eyebrow">${escapeHtml(meta.label)}</span>
    <span class="tile-value">${fmtFeature(meta, now)}</span>
    <span class="tile-foot">
      <span class="muted">${now === null ? "not available at cutoff" : `${fmtFeatureDelta(meta, delta)} vs prior meeting`}</span>
      ${sparkline(history, 84, 24)}
    </span>
  </button>`;
}

function conditionalMeans(data: BankData, meta: FeatureMeta): string {
  const rows = DIRECTIONS.map((direction) => {
    const values = data.meetings
      .filter((m) => m.ground_truth.direction === direction)
      .map((m) => value(m, meta.key))
      .filter((v): v is number => v !== null);
    const mean = values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
    return `<div class="mini-row"><span>${directionBadge(direction)}</span>
      <span class="num">${fmtFeature(meta, mean)}</span><span class="muted">${values.length} meetings</span></div>`;
  }).join("");
  return `<div class="mini-table"><div class="eyebrow">Average reading before each outcome</div>${rows}
    <p class="footnote">Descriptive averages over the backtest sample, not a causal estimate.</p></div>`;
}

export function renderMacro(): string {
  const data = activeBank();
  if (!data || !data.meetings.length) return `<p class="empty">No dataset available for this bank.</p>`;
  const meeting = selectedMeeting(data)!;
  const index = data.meetings.findIndex((m) => m.meeting_id === meeting.meeting_id);
  const feature = selectedFeature(data);

  const groups = GROUPS.map((group) => {
    const features = data.info.features.filter((f) => f.group === group.id);
    if (!features.length) return "";
    return `<section class="group">
      <header class="group-head"><h3>${group.title}</h3><span class="muted">${group.blurb}</span></header>
      <div class="tile-grid">${features.map((f) => tile(data, f, index, f.key === feature?.key)).join("")}</div>
    </section>`;
  }).join("");

  const seriesNote = feature?.series.length
    ? `Source series: ${feature.series.map(escapeHtml).join(", ")}`
    : "Derived from the policy rate";

  return `
  <div class="page-head">
    <div>
      <h1>Macro dashboard</h1>
      <p class="lede">Every reading is the value published as of the cutoff, the day before the decision — never a later revision.</p>
    </div>
    <label class="field">As known before
      <select id="meeting-select">${[...data.meetings].reverse().map((m) =>
        `<option value="${m.meeting_id}"${m.meeting_id === meeting.meeting_id ? " selected" : ""}>${fmtDate(m.decision_date)} · ${m.meeting_id}</option>`).join("")}
      </select>
    </label>
  </div>

  ${feature ? `
  <section class="card">
    <header class="card-head">
      <div><h2>${escapeHtml(feature.label)}</h2><p class="muted">${escapeHtml(feature.description)} · ${seriesNote}</p></div>
      <div class="stat"><span class="eyebrow">At cutoff ${fmtDate(meeting.cutoff_date)}</span><span class="big">${fmtFeature(feature, value(meeting, feature.key))}</span></div>
    </header>
    <div class="chart-split">
      <div>
        <div id="macro-chart" class="chart" style="height:260px" role="img" aria-label="${escapeHtml(feature.label)} as known before each meeting"></div>
        <div class="eyebrow chart-sub">${escapeHtml(data.info.rate_label)} after each decision</div>
        <div id="macro-rate" class="chart" style="height:130px" role="img" aria-label="Policy rate path"></div>
      </div>
      ${conditionalMeans(data, feature)}
    </div>
  </section>` : ""}

  ${groups}

  ${data.info.data_notes.length ? `<div class="notice"><b>Data notes.</b> ${data.info.data_notes.map(escapeHtml).join(" ")}</div>` : ""}`;
}

export function mountMacro(): void {
  const data = activeBank();
  if (!data) return;
  const feature = selectedFeature(data);
  if (!feature) return;
  const labels = data.meetings.map((m) => fmtMonth(m.decision_date));
  lineChart(
    document.getElementById("macro-chart"), labels,
    [{ name: feature.label, values: data.meetings.map((m) => value(m, feature.key)) }],
    (v) => fmtFeature(feature, v),
  );
  lineChart(
    document.getElementById("macro-rate"), labels,
    [{
      name: data.info.rate_label, step: true,
      values: data.meetings.map((m) => (m.ground_truth.target_upper + m.ground_truth.target_lower) / 2),
    }],
    (v) => `${v.toFixed(2)}%`,
  );
}
