import {
  directionBadge, escapeHtml, fmtBps, fmtMove, fmtDate, fmtPct, isBaseline, modelKey, modelLabel,
  primaryModel, rateAfter, rateBars, rateBefore, rateOutcomes, sparkline, verdictBadge,
} from "../format";
import { latestMeeting, state } from "../store";
import type { BankData } from "../types";

function bankCard(data: BankData): string {
  const { info, meetings, evaluation } = data;
  const last = latestMeeting(data);
  if (!last) {
    return `<article class="card bank-card"><header class="bank-head"><div><div class="eyebrow">${escapeHtml(info.body)} · ${escapeHtml(info.region)}</div>
      <h2>${escapeHtml(info.name)}</h2></div></header>
      <p class="empty">No point-in-time dataset has been built for this bank yet.</p></article>`;
  }
  const model = primaryModel(evaluation.models);
  const call = model ? last.predictions.find((p) => modelKey(p) === modelKey(model)) : undefined;
  const truth = last.ground_truth;
  const path = meetings.map((m) => (m.ground_truth.target_upper + m.ground_truth.target_lower) / 2);
  const others = last.predictions.filter((p) => !call || modelKey(p) !== modelKey(call));

  const callBlock = call ? `
    <div class="call">
      <div class="call-head">
        <div>
          <div class="eyebrow">Model call · ${escapeHtml(modelLabel(call))}</div>
          <div class="call-main">${directionBadge(call.direction)} <span class="call-bps">${fmtMove(call.delta_bps)}</span></div>
        </div>
        <div class="call-conf"><span class="big">${fmtPct(call.confidence, 0)}</span><span class="eyebrow">confidence</span></div>
      </div>
      <div class="eyebrow ratebars-title">Probability by ${escapeHtml(info.rate_label.toLowerCase())} after the meeting</div>
      ${rateBars(rateOutcomes(info, truth, call))}
      <p class="footnote">The model states one move and a confidence. The remaining probability is split evenly between the other two directions, one 25 bp step from the current rate. These are not market-implied probabilities.</p>
    </div>` : `<p class="empty">No prediction recorded for this meeting.</p>`;

  return `
  <article class="card bank-card">
    <header class="bank-head">
      <div>
        <div class="eyebrow">${escapeHtml(info.body)} · ${escapeHtml(info.region)}</div>
        <h2>${escapeHtml(info.name)}</h2>
      </div>
      <span class="chip ${info.has_ai ? "chip-accent" : ""}">${info.has_ai ? "AI model + baselines" : "Baselines only"}</span>
    </header>

    <div class="rate-row">
      <div>
        <div class="eyebrow">${escapeHtml(info.rate_label)}</div>
        <div class="hero">${rateAfter(info, truth)}</div>
        <div class="muted">after the ${fmtDate(last.decision_date)} decision</div>
      </div>
      <div class="rate-spark">${sparkline(path, 180, 44)}<div class="muted">${fmtDate(info.first_decision)} → ${fmtDate(info.last_decision)}</div></div>
    </div>

    <div class="split">
      <div class="fact"><span class="eyebrow">Latest evaluated meeting</span><b>${fmtDate(last.decision_date)}</b><span class="muted">${escapeHtml(last.meeting_id)} · cutoff ${fmtDate(last.cutoff_date)}</span></div>
      <div class="fact"><span class="eyebrow">Actual decision</span><b>${directionBadge(truth.direction)} ${fmtBps(truth.delta_bps)}</b><span class="muted">${rateBefore(info, truth)} → ${rateAfter(info, truth)}</span></div>
      <div class="fact"><span class="eyebrow">Outcome</span><b>${call ? verdictBadge(call.direction === truth.direction) : "—"}</b><span class="muted">${model ? `${fmtPct(model.direction_accuracy)} direction accuracy over ${model.total_meetings} meetings` : ""}</span></div>
    </div>

    ${callBlock}

    ${others.length ? `<div class="mini-table"><div class="eyebrow">Other models on this meeting</div>
      ${others.map((p) => `<div class="mini-row"><span>${escapeHtml(modelLabel(p))}</span>
        <span>${directionBadge(p.direction)} <span class="num">${fmtBps(p.delta_bps)}</span></span>
        <span>${verdictBadge(p.direction === truth.direction)}</span></div>`).join("")}</div>` : ""}

    ${model && isBaseline(model) ? `<p class="footnote">No AI inference has been run for this bank; the headline call is the most accurate rule-based baseline.</p>` : ""}

    <footer class="card-actions">
      <a class="btn btn-primary" href="#/analysis/${info.code}/${last.meeting_id}">Why this call</a>
      <a class="btn" href="#/macro/${info.code}">Macro conditions</a>
      <a class="btn" href="#/audit/${info.code}/${last.meeting_id}">Audit the data</a>
    </footer>
  </article>`;
}

export function renderOverview(): string {
  const banks = state.bankOrder.map((code) => state.banks[code]).filter((b): b is BankData => Boolean(b));
  const lastDates = banks.map((b) => b.info.last_decision).filter((d): d is string => Boolean(d)).sort();
  return `
  <div class="page-head">
    <div>
      <h1>Monetary policy outlook</h1>
      <p class="lede">What each model expected, what the central bank did, and the evidence behind the call — using only information available the day before the decision.</p>
    </div>
  </div>
  <div class="notice">
    <b>Historical backtest, not a live forecast.</b>
    The dataset covers scheduled meetings up to ${fmtDate(lastDates[lastDates.length - 1])}. Each card shows the most recent meeting in the dataset; no upcoming meeting has been scored yet.
  </div>
  <div class="bank-grid">${banks.map(bankCard).join("")}</div>`;
}
