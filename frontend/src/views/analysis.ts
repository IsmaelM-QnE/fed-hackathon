import {
  directionBadge, escapeHtml, fmtBps, fmtDate, fmtFeature, fmtMove, fmtPct, isBaseline, modelKey,
  modelLabel, rateAfter, rateBars, rateBefore, rateOutcomes, verdictBadge,
} from "../format";
import { activeBank, selectedMeeting, state } from "../store";
import type { BankData, MeetingSummary, PredictionRecord } from "../types";

function aiCalls(meeting: MeetingSummary): PredictionRecord[] {
  return meeting.predictions.filter((p) => !isBaseline(p)).sort((a, b) => a.round_id.localeCompare(b.round_id));
}

function chosenCall(data: BankData, meeting: MeetingSummary): PredictionRecord | undefined {
  const calls = aiCalls(meeting);
  const wanted = state.modelKey[data.info.code];
  return calls.find((p) => modelKey(p) === wanted) ?? calls[0];
}

function evidence(data: BankData, meeting: MeetingSummary): string {
  return `<div class="evidence">${data.info.features.map((f) => `
    <div class="evidence-item" title="${escapeHtml(f.description)}">
      <span class="eyebrow">${escapeHtml(f.label)}</span>
      <span class="num">${fmtFeature(f, meeting.derived_features[f.key])}</span>
    </div>`).join("")}</div>`;
}

function crossChecks(meeting: MeetingSummary): string {
  const rules = meeting.predictions.filter(isBaseline);
  if (!rules.length) return "";
  return `<section class="card">
    <header class="card-head"><div><h2>Rule-based cross-checks</h2>
      <p class="muted">Deterministic baselines computed from the same snapshot. They show how far the data sits from each rule's threshold.</p></div></header>
    <div class="rules">${rules.map((p) => `
      <div class="rule">
        <div class="rule-head"><b>${escapeHtml(modelLabel(p))}</b>
          <span>${directionBadge(p.direction)} <span class="num">${fmtBps(p.delta_bps)}</span> ${verdictBadge(p.direction === meeting.ground_truth.direction)}</span></div>
        <p>${escapeHtml(p.reasoning)}</p>
      </div>`).join("")}</div>
  </section>`;
}

export function renderAnalysis(): string {
  const data = activeBank();
  if (!data || !data.meetings.length) return `<p class="empty">No dataset available for this bank.</p>`;
  const meeting = selectedMeeting(data)!;
  const truth = meeting.ground_truth;
  const calls = aiCalls(meeting);
  const call = chosenCall(data, meeting);

  const head = `
  <div class="page-head">
    <div>
      <h1>AI analysis</h1>
      <p class="lede">The model's call for one meeting, the drivers it cited and the exact snapshot it was given.</p>
    </div>
    <div class="field-row">
      ${calls.length > 1 ? `<label class="field">Inference round
        <select id="model-select">${calls.map((p) => `<option value="${escapeHtml(modelKey(p))}"${call && modelKey(p) === modelKey(call) ? " selected" : ""}>${escapeHtml(modelLabel(p))}</option>`).join("")}</select></label>` : ""}
      <label class="field">Meeting
        <select id="meeting-select">${[...data.meetings].reverse().map((m) =>
          `<option value="${m.meeting_id}"${m.meeting_id === meeting.meeting_id ? " selected" : ""}>${fmtDate(m.decision_date)} · ${m.meeting_id}</option>`).join("")}
        </select>
      </label>
    </div>
  </div>`;

  const outcome = `
    <div class="split">
      <div class="fact"><span class="eyebrow">Decision date</span><b>${fmtDate(meeting.decision_date)}</b><span class="muted">cutoff ${fmtDate(meeting.cutoff_date)}</span></div>
      <div class="fact"><span class="eyebrow">Actual decision</span><b>${directionBadge(truth.direction)} ${fmtBps(truth.delta_bps)}</b><span class="muted">${rateBefore(data.info, truth)} → ${rateAfter(data.info, truth)}</span></div>
      <div class="fact"><span class="eyebrow">Model outcome</span><b>${call ? verdictBadge(call.direction === truth.direction) : "—"}</b><span class="muted">${call ? (call.delta_bps === truth.delta_bps ? "size matched exactly" : `size off by ${Math.abs(call.delta_bps - truth.delta_bps)} bps`) : ""}</span></div>
    </div>`;

  if (!call) {
    return `${head}
    <section class="card">
      <h2>No AI inference for this meeting</h2>
      <p class="muted">${data.info.has_ai
        ? "This meeting has not been scored by the AI model in any round."
        : `AI inference has not been run for the ${escapeHtml(data.info.name)} yet. The point-in-time snapshot and rule-based baselines below are real and ready for it.`}</p>
      ${outcome}
    </section>
    ${crossChecks(meeting)}
    <section class="card"><header class="card-head"><div><h2>Snapshot available at cutoff</h2></div></header>${evidence(data, meeting)}</section>`;
  }

  return `${head}
  <section class="card">
    <div class="verdict-grid">
      <div>
        <div class="eyebrow">${escapeHtml(modelLabel(call))} · prompt ${escapeHtml(call.prompt_version ?? "v1")}</div>
        <h2 class="question">Why did the model expect the ${escapeHtml(data.info.body)} to ${call.direction.toUpperCase()}?</h2>
        <div class="call-main">${directionBadge(call.direction)} <span class="call-bps">${fmtMove(call.delta_bps)}</span>
          <span class="muted">· ${fmtPct(call.confidence, 0)} confidence · rate expected at ${escapeHtml(rateOutcomes(data.info, truth, call).find((o) => o.isCall)?.label ?? "")}</span></div>
        <p class="conclusion">${escapeHtml(call.reasoning)}</p>
      </div>
      <div>
        <div class="eyebrow">Probability by rate after the meeting</div>
        ${rateBars(rateOutcomes(data.info, truth, call))}
        <p class="footnote">Derived from the model's stated confidence; the remainder is split evenly one 25 bp step either side. Not market-implied.</p>
      </div>
    </div>
    ${outcome}
  </section>

  <section class="card">
    <header class="card-head"><div><h2>Key drivers cited by the model</h2>
      <p class="muted">Verbatim from the model output. The model saw anonymised data with no dates, years or names.</p></div></header>
    <ol class="drivers">${call.key_drivers.map((d) => `<li>${escapeHtml(d)}</li>`).join("")}</ol>
  </section>

  ${calls.length > 1 ? `<section class="card">
    <header class="card-head"><div><h2>Across inference rounds</h2></div></header>
    <div class="mini-table">${calls.map((p) => `<div class="mini-row"><span>${escapeHtml(modelLabel(p))} · prompt ${escapeHtml(p.prompt_version ?? "v1")}</span>
      <span>${directionBadge(p.direction)} <span class="num">${fmtBps(p.delta_bps)}</span> <span class="muted">${fmtPct(p.confidence, 0)}</span></span>
      <span>${verdictBadge(p.direction === truth.direction)}</span></div>`).join("")}</div>
  </section>` : ""}

  ${crossChecks(meeting)}

  <section class="card">
    <header class="card-head"><div><h2>Snapshot the model was given</h2>
      <p class="muted">Derived indicators as of ${fmtDate(meeting.cutoff_date)}.</p></div>
      <a class="btn" href="#/audit/${data.info.code}/${meeting.meeting_id}">Open full audit file</a></header>
    ${evidence(data, meeting)}
  </section>`;
}
