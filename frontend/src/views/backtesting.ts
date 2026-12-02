import { barChart, calibrationChart, timelineChart } from "../charts";
import type { CalibrationBucket } from "../charts";
import {
  DIRECTIONS, directionBadge, escapeHtml, fmtBps, fmtDate, fmtMonth, fmtPct, isBaseline, modelKey, modelLabel,
  primaryModel, rateAfter, rateBefore,
} from "../format";
import { activeBank, navigate, state } from "../store";
import type { AppState } from "../store";
import type { BankData, ModelMetrics, PredictionRecord } from "../types";

const METRICS: Array<{ id: AppState["metric"]; label: string; higherBetter: boolean; pct: boolean }> = [
  { id: "direction_accuracy", label: "Direction accuracy", higherBetter: true, pct: true },
  { id: "exact_bps_accuracy", label: "Exact bps accuracy", higherBetter: true, pct: true },
  { id: "macro_f1", label: "Macro-F1", higherBetter: true, pct: false },
  { id: "brier_score", label: "Brier score", higherBetter: false, pct: false },
];

function scopedModels(data: BankData): ModelMetrics[] {
  const { evaluation } = data;
  return state.sharedOnly && evaluation.shared_comparison.length ? evaluation.shared_comparison : evaluation.models;
}

function chosenModel(data: BankData): ModelMetrics | null {
  const models = scopedModels(data);
  const wanted = state.modelKey[data.info.code];
  return models.find((m) => modelKey(m) === wanted) ?? primaryModel(models);
}

function callsFor(data: BankData, model: ModelMetrics): Array<{ meetingIndex: number; call: PredictionRecord }> {
  const shared = new Set(data.evaluation.shared_meeting_ids);
  return data.meetings.flatMap((meeting, meetingIndex) => {
    if (state.sharedOnly && shared.size && !shared.has(meeting.meeting_id)) return [];
    const call = meeting.predictions.find((p) => modelKey(p) === modelKey(model));
    return call ? [{ meetingIndex, call }] : [];
  });
}

function calibration(data: BankData, model: ModelMetrics): CalibrationBucket[] {
  const edges = [0, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0001];
  const buckets = edges.slice(0, -1).map((low, i) => ({ low, high: edges[i + 1], hits: 0, conf: 0, count: 0 }));
  for (const { meetingIndex, call } of callsFor(data, model)) {
    const bucket = buckets.find((b) => call.confidence >= b.low && call.confidence < b.high);
    if (!bucket) continue;
    bucket.count += 1;
    bucket.conf += call.confidence;
    bucket.hits += call.direction === data.meetings[meetingIndex].ground_truth.direction ? 1 : 0;
  }
  return buckets.filter((b) => b.count).map((b) => ({
    label: b.low === 0 ? "<50%" : b.high > 1 ? "90–100%" : `${Math.round(b.low * 100)}–${Math.round(b.high * 100)}%`,
    expected: b.conf / b.count,
    observed: b.hits / b.count,
    count: b.count,
  }));
}

function confusion(model: ModelMetrics): string {
  const max = Math.max(1, ...DIRECTIONS.flatMap((a) => DIRECTIONS.map((p) => model.confusion_matrix[a][p])));
  const cell = (count: number): string => {
    const strength = Math.round((count / max) * 100);
    return `<td class="cm-cell${strength > 55 ? " cm-dark" : ""}" style="background:color-mix(in srgb, var(--series-1) ${strength}%, var(--surface))">${count}</td>`;
  };
  return `<table class="cm">
    <thead><tr><th></th>${DIRECTIONS.map((d) => `<th>Predicted ${d}</th>`).join("")}<th>Recall</th></tr></thead>
    <tbody>${DIRECTIONS.map((actual) => `<tr><th>Actual ${actual}</th>
      ${DIRECTIONS.map((predicted) => cell(model.confusion_matrix[actual][predicted])).join("")}
      <td class="num">${model.per_class[actual].support ? fmtPct(model.per_class[actual].recall, 0) : "—"}</td></tr>`).join("")}
    </tbody></table>`;
}

function errorSlices(data: BankData, model: ModelMetrics): string {
  const analysis = data.evaluation.error_analysis.find((e) => modelKey(e) === modelKey(model));
  const slice = analysis?.slices.turning_points;
  if (!slice) return `<p class="empty">No error analysis for this model.</p>`;
  const byId = new Map(data.meetings.map((m) => [m.meeting_id, m]));
  const rows = slice.errors.map((error) => {
    const meeting = byId.get(error.meeting_id);
    return `<tr class="row-link" data-meeting="${escapeHtml(error.meeting_id)}">
      <td>${fmtDate(meeting?.decision_date)}</td><td class="muted">${escapeHtml(error.meeting_id)}</td>
      <td>${directionBadge(error.actual_direction)} <span class="num">${fmtBps(error.actual_delta_bps)}</span></td>
      <td>${directionBadge(error.predicted_direction)} <span class="num">${fmtBps(error.predicted_delta_bps)}</span></td></tr>`;
  }).join("");
  return `
    <div class="split">
      <div class="fact"><span class="eyebrow">Turning points in sample</span><b>${slice.total_meetings}</b><span class="muted">first move after a hold or reversal</span></div>
      <div class="fact"><span class="eyebrow">Direction missed</span><b>${slice.direction_error_count} of ${slice.total_meetings}</b><span class="muted">${slice.total_meetings ? fmtPct(1 - slice.direction_error_count / slice.total_meetings, 0) : "—"} caught</span></div>
      <div class="fact"><span class="eyebrow">Size missed</span><b>${slice.exact_bps_error_count} of ${slice.total_meetings}</b><span class="muted">direction or bps wrong</span></div>
    </div>
    ${rows ? `<table class="table"><thead><tr><th>Meeting</th><th></th><th>Actual</th><th>Predicted</th></tr></thead><tbody>${rows}</tbody></table>`
      : `<p class="muted">Every turning point was called with the right direction and size.</p>`}
    <p class="footnote">Full-sample slice. It does not narrow with the shared-meetings scope.</p>`;
}

export function renderBacktesting(): string {
  const data = activeBank();
  if (!data || !data.evaluation.models.length) return `<p class="empty">No evaluation available for this bank.</p>`;
  const models = scopedModels(data);
  const model = chosenModel(data)!;
  const metric = METRICS.find((m) => m.id === state.metric)!;
  const sharedCount = data.evaluation.shared_meeting_ids.length;
  const uneven = new Set(data.evaluation.models.map((m) => m.total_meetings)).size > 1;

  return `
  <div class="page-head">
    <div>
      <h1>Backtesting</h1>
      <p class="lede">Out-of-sample track record over ${data.evaluation.total_meetings} ${escapeHtml(data.info.body)} meetings, ${fmtDate(data.info.first_decision)} to ${fmtDate(data.info.last_decision)}.</p>
    </div>
  </div>

  <div class="filters">
    <label class="field">Model
      <select id="model-select">${models.map((m) => `<option value="${escapeHtml(modelKey(m))}"${modelKey(m) === modelKey(model) ? " selected" : ""}>${escapeHtml(modelLabel(m))}</option>`).join("")}</select>
    </label>
    <div class="field">Comparison set
      <div class="segmented" role="group" aria-label="Comparison set">
        <button data-shared="0" class="${state.sharedOnly ? "" : "on"}">All evaluated</button>
        <button data-shared="1" class="${state.sharedOnly ? "on" : ""}"${sharedCount ? "" : " disabled"}>Shared meetings (${sharedCount})</button>
      </div>
    </div>
  </div>

  ${uneven && !state.sharedOnly ? `<div class="notice"><b>Models cover different meetings.</b> Some rounds are incomplete, so their scores are not like-for-like. Switch to “Shared meetings” to compare every model on the same ${sharedCount} meetings.</div>` : ""}

  <div class="kpi-row">
    <div class="kpi"><span class="eyebrow">Direction accuracy</span><span class="big">${fmtPct(model.direction_accuracy)}</span><span class="muted">${model.total_meetings} meetings</span></div>
    <div class="kpi"><span class="eyebrow">Exact bps accuracy</span><span class="big">${fmtPct(model.exact_bps_accuracy)}</span><span class="muted">direction and size</span></div>
    <div class="kpi"><span class="eyebrow">Macro-F1</span><span class="big">${model.macro_f1.toFixed(3)}</span><span class="muted">cut / hold / hike balanced</span></div>
    <div class="kpi"><span class="eyebrow">Brier score</span><span class="big">${model.brier_score.toFixed(3)}</span><span class="muted">lower is better · log-loss ${model.log_loss.toFixed(3)}</span></div>
  </div>

  <section class="card">
    <header class="card-head">
      <div><h2>Model comparison</h2><p class="muted">${metric.label}${metric.higherBetter ? "" : " — lower is better"} · AI rounds in full colour, baselines muted</p></div>
      <label class="field">Metric
        <select id="metric-select">${METRICS.map((m) => `<option value="${m.id}"${m.id === metric.id ? " selected" : ""}>${m.label}</option>`).join("")}</select>
      </label>
    </header>
    <div id="bt-bars" class="chart" style="height:${Math.max(150, models.length * 42 + 30)}px" role="img" aria-label="${metric.label} by model"></div>
    <table class="table">
      <thead><tr><th>Model</th><th class="r">Meetings</th><th class="r">Direction</th><th class="r">Exact bps</th><th class="r">Macro-F1</th><th class="r">Brier</th><th class="r">Log-loss</th></tr></thead>
      <tbody>${models.map((m) => `<tr${modelKey(m) === modelKey(model) ? ` class="row-on"` : ""}>
        <td>${escapeHtml(modelLabel(m))}</td><td class="r num">${m.total_meetings}</td>
        <td class="r num">${fmtPct(m.direction_accuracy)}</td><td class="r num">${fmtPct(m.exact_bps_accuracy)}</td>
        <td class="r num">${m.macro_f1.toFixed(3)}</td><td class="r num">${m.brier_score.toFixed(3)}</td><td class="r num">${m.log_loss.toFixed(3)}</td></tr>`).join("")}
      </tbody>
    </table>
  </section>

  <section class="card">
    <header class="card-head"><div><h2>Prediction timeline</h2>
      <p class="muted">${escapeHtml(modelLabel(model))} against the realised policy path. Click a meeting to open its audit file.</p></div></header>
    <div id="bt-timeline" class="chart" style="height:320px" role="img" aria-label="Policy rate path with correct and incorrect calls"></div>
  </section>

  <div class="two-col">
    <section class="card">
      <header class="card-head"><div><h2>Confusion matrix</h2><p class="muted">${escapeHtml(modelLabel(model))} · counts of meetings</p></div></header>
      ${confusion(model)}
    </section>
    <section class="card">
      <header class="card-head"><div><h2>Calibration</h2><p class="muted">Does stated confidence match how often the call was right?</p></div></header>
      <div id="bt-calibration" class="chart" style="height:240px" role="img" aria-label="Observed hit rate by confidence bucket"></div>
      <p class="footnote">${isBaseline(model) ? "Baselines use a fixed confidence, so they fall in a single bucket." : "Bars above the dot mean the model was under-confident in that bucket; below, over-confident."}</p>
    </section>
  </div>

  <section class="card">
    <header class="card-head"><div><h2>Turning points</h2><p class="muted">Where every model struggles most: the first move of a new cycle.</p></div></header>
    ${errorSlices(data, model)}
  </section>`;
}

export function mountBacktesting(): void {
  const data = activeBank();
  if (!data || !data.evaluation.models.length) return;
  const models = scopedModels(data);
  const model = chosenModel(data)!;
  const metric = METRICS.find((m) => m.id === state.metric)!;
  const fmt = (v: number): string => (metric.pct ? fmtPct(v) : v.toFixed(3));

  barChart(
    document.getElementById("bt-bars"),
    models.map((m) => ({ label: modelLabel(m), value: m[metric.id], highlight: !isBaseline(m) })),
    fmt, metric.pct ? 1 : undefined,
  );

  const calls = new Map(callsFor(data, model).map(({ meetingIndex, call }) => [meetingIndex, call]));
  timelineChart(
    document.getElementById("bt-timeline"),
    data.meetings.map((meeting, index) => {
      const truth = meeting.ground_truth;
      const call = calls.get(index);
      return {
        meetingId: meeting.meeting_id,
        label: fmtMonth(meeting.decision_date),
        rate: (truth.target_upper + truth.target_lower) / 2,
        correct: call ? call.direction === truth.direction : null,
        tooltip: [
          `Before: ${rateBefore(data.info, truth)}`,
          `Decided: ${truth.direction.toUpperCase()} ${fmtBps(truth.delta_bps)} → ${rateAfter(data.info, truth)}`,
          call
            ? `Predicted: ${call.direction.toUpperCase()} ${fmtBps(call.delta_bps)} at ${fmtPct(call.confidence, 0)} confidence`
            : "Not scored by this model",
          ...(call ? [call.direction === truth.direction ? "✓ Correct direction" : "✕ Incorrect direction"] : []),
        ],
      };
    }),
    data.info.rate_label,
    (meetingId) => navigate("audit", data.info.code, meetingId),
  );

  calibrationChart(document.getElementById("bt-calibration"), calibration(data, model));
}
