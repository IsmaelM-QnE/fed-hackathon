import {
  directionBadge, escapeHtml, fmtBps, fmtDate, fmtFeature, fmtPct, modelLabel, rateAfter, rateBefore, verdictBadge,
} from "../format";
import { activeBank, detailKey, selectedMeeting, state, turningPoints } from "../store";
import type { BankData, MeetingDetailResponse, MeetingSummary } from "../types";

type Packet = MeetingDetailResponse["packet"];

interface Check {
  label: string;
  detail: string;
  pass: boolean;
}

function dayBefore(iso: string): string {
  const day = new Date(`${iso}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() - 1);
  return day.toISOString().slice(0, 10);
}

/** Re-derives the anti-leakage invariants in the browser from the raw packet, independently of the backend. */
function runChecks(detail: MeetingDetailResponse): Check[] {
  const packet = detail.packet;
  const points = [...packet.macro_vintages, ...packet.market_series];
  const latestObs = points.map((p) => p.obs_date).sort().pop() ?? "";
  const vintages = new Set(points.map((p) => p.vintage_date ?? "missing"));
  const prompts = Object.values(detail.prompts).filter((p): p is string => Boolean(p));
  const checks: Check[] = [
    {
      label: "Cutoff is the day before the decision",
      detail: `${packet.cutoff_date} = ${packet.decision_date} − 1 day`,
      pass: packet.cutoff_date === dayBefore(packet.decision_date),
    },
    {
      label: "No observation dated after the cutoff",
      detail: `${points.length} observations · latest ${latestObs || "n/a"}`,
      pass: points.every((p) => p.obs_date <= packet.cutoff_date),
    },
    {
      label: "Every series uses the cutoff vintage",
      detail: `vintage date(s): ${[...vintages].join(", ") || "n/a"}`,
      pass: points.length > 0 && vintages.size === 1 && vintages.has(packet.cutoff_date),
    },
    {
      label: "Only the preceding statement is visible",
      detail: packet.prev_statement ? `statement of ${packet.prev_statement.meeting_date}` : "no previous statement",
      pass: !packet.prev_statement || packet.prev_statement.meeting_date <= packet.cutoff_date,
    },
  ];
  if (prompts.length) {
    checks.push({
      label: "Prompt carries no calendar year",
      detail: `${prompts.length} anonymised prompt version(s) scanned`,
      pass: prompts.every((p) => !/(?<!\d)(?:199\d|20\d{2})(?!\d)/.test(p)),
    });
  }
  return checks;
}

function seriesLabel(data: BankData, id: string): string {
  return data.info.series.find((s) => s.id === id)?.label ?? id;
}

function macroTable(data: BankData, packet: Packet): string {
  const bySeries = new Map<string, Packet["macro_vintages"]>();
  for (const point of packet.macro_vintages) {
    bySeries.set(point.series_id, [...(bySeries.get(point.series_id) ?? []), point]);
  }
  const rows = [...bySeries.entries()].map(([id, points]) => {
    const latest = [...points].sort((a, b) => a.obs_date.localeCompare(b.obs_date)).pop()!;
    return `<tr><td>${escapeHtml(seriesLabel(data, id))}</td><td class="mono">${escapeHtml(id)}</td>
      <td class="r num">${latest.value.toLocaleString("en-GB", { maximumFractionDigits: 3 })}</td>
      <td>${fmtDate(latest.obs_date)}</td><td>${fmtDate(latest.vintage_date)}</td><td class="r num">${points.length}</td></tr>`;
  }).join("");
  return `<table class="table"><thead><tr><th>Series</th><th>ID</th><th class="r">Latest value</th><th>Observation</th><th>Vintage</th><th class="r">Points</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function marketTable(data: BankData, packet: Packet): string {
  if (!packet.market_series.length) return `<p class="muted">No market series in this packet.</p>`;
  return `<table class="table"><thead><tr><th>Series</th><th>ID</th><th class="r">Value</th><th>Observation</th><th>Vintage</th></tr></thead>
    <tbody>${packet.market_series.map((p) => `<tr><td>${escapeHtml(seriesLabel(data, p.series_id))}</td><td class="mono">${escapeHtml(p.series_id)}</td>
      <td class="r num">${p.value.toLocaleString("en-GB", { maximumFractionDigits: 4 })}</td><td>${fmtDate(p.obs_date)}</td><td>${fmtDate(p.vintage_date)}</td></tr>`).join("")}</tbody></table>`;
}

function meetingList(data: BankData, selected: MeetingSummary): string {
  const turning = turningPoints(data.meetings);
  const filter = state.auditFilter;
  const items = [...data.meetings].reverse().filter((m) =>
    filter === "all" || (filter === "turning" ? turning.has(m.meeting_id) : m.ground_truth.direction === filter));
  const filters: Array<[typeof filter, string]> = [["all", "All"], ["cut", "Cuts"], ["hold", "Holds"], ["hike", "Hikes"], ["turning", "Turning points"]];
  return `<aside class="card list-card">
    <div class="chips">${filters.map(([id, label]) => `<button class="chip-btn${filter === id ? " on" : ""}" data-filter="${id}">${label}</button>`).join("")}</div>
    <div class="list" role="listbox" aria-label="Meetings">${items.map((m) => `
      <a class="list-item${m.meeting_id === selected.meeting_id ? " on" : ""}" href="#/audit/${data.info.code}/${m.meeting_id}">
        <span><b>${fmtDate(m.decision_date)}</b><span class="muted"> · ${escapeHtml(m.meeting_id)}</span></span>
        <span>${directionBadge(m.ground_truth.direction)} <span class="num">${fmtBps(m.ground_truth.delta_bps)}</span></span>
      </a>`).join("") || `<p class="empty">No meetings match.</p>`}</div>
  </aside>`;
}

function detailPane(data: BankData, meeting: MeetingSummary): string {
  const detail = state.detail[detailKey(data.info.code, meeting.meeting_id)];
  const truth = meeting.ground_truth;
  const header = `
    <section class="card">
      <header class="card-head">
        <div><div class="eyebrow">Meeting ${escapeHtml(meeting.meeting_id)} · ${escapeHtml(data.info.body)}</div>
          <h2 class="question">${fmtDate(meeting.decision_date)}</h2>
          <p class="muted">Information cutoff: ${fmtDate(meeting.cutoff_date)}</p></div>
        <button class="btn" id="download-packet"${detail ? "" : " disabled"}>Download packet JSON</button>
      </header>
      <div class="split">
        <div class="fact"><span class="eyebrow">Actual decision</span><b>${directionBadge(truth.direction)} ${fmtBps(truth.delta_bps)}</b><span class="muted">${rateBefore(data.info, truth)} → ${rateAfter(data.info, truth)}</span></div>
        <div class="fact"><span class="eyebrow">Rate observed</span><b>${fmtDate(meeting.audit.pre_target_obs_date)} → ${fmtDate(meeting.audit.post_target_obs_date)}</b><span class="muted">pre and post decision readings used for the label</span></div>
        <div class="fact"><span class="eyebrow">Vintage date</span><b>${fmtDate(meeting.audit.macro_vintage_date ?? meeting.cutoff_date)}</b><span class="muted">all series as published on this day</span></div>
      </div>
    </section>`;

  const predictions = `
    <section class="card">
      <header class="card-head"><div><h2>Prediction vs actual</h2></div></header>
      ${meeting.predictions.length ? `<table class="table"><thead><tr><th>Model</th><th>Prediction</th><th class="r">Confidence</th><th>Outcome</th></tr></thead>
        <tbody>${meeting.predictions.map((p) => `<tr><td>${escapeHtml(modelLabel(p))}</td>
          <td>${directionBadge(p.direction)} <span class="num">${fmtBps(p.delta_bps)}</span></td>
          <td class="r num">${fmtPct(p.confidence, 0)}</td><td>${verdictBadge(p.direction === truth.direction)}</td></tr>`).join("")}</tbody></table>`
        : `<p class="empty">No predictions recorded.</p>`}
    </section>`;

  if (!detail) return `${header}${predictions}<section class="card"><p class="muted">Loading packet…</p></section>`;

  const packet = detail.packet;
  const checks = runChecks(detail);
  const failed = checks.filter((c) => !c.pass).length;
  const promptVersions = (["v1", "v2"] as const).filter((v) => detail.prompts[v]);
  const promptTab = promptVersions.includes(state.promptTab) ? state.promptTab : promptVersions[0];
  const statement = packet.prev_statement;

  return `${header}
    <section class="card">
      <header class="card-head"><div><h2>Point-in-time checks</h2>
        <p class="muted">Recomputed in your browser from the raw packet.</p></div>
        <span class="verdict ${failed ? "verdict-bad" : "verdict-ok"}"><span aria-hidden="true">${failed ? "✕" : "✓"}</span> ${failed ? `${failed} check(s) failed` : "Auditable · all checks pass"}</span></header>
      <ul class="checks">${checks.map((c) => `<li><span class="verdict ${c.pass ? "verdict-ok" : "verdict-bad"}"><span aria-hidden="true">${c.pass ? "✓" : "✕"}</span> ${c.pass ? "Pass" : "Fail"}</span>
        <span><b>${escapeHtml(c.label)}</b><span class="muted"> · ${escapeHtml(c.detail)}</span></span></li>`).join("")}</ul>
    </section>
    ${predictions}
    <section class="card">
      <header class="card-head"><div><h2>1 · Macro indicators</h2><p class="muted">${packet.macro_vintages.length} vintage observations. Latest reading per series shown.</p></div></header>
      ${macroTable(data, packet)}
    </section>
    <section class="card">
      <header class="card-head"><div><h2>2 · Market indicators</h2><p class="muted">Last available reading at the cutoff.</p></div></header>
      ${marketTable(data, packet)}
    </section>
    <section class="card">
      <header class="card-head"><div><h2>3 · Previous statement</h2>
        <p class="muted">${statement ? `Published ${fmtDate(statement.meeting_date)}` : "None visible for this meeting"}</p></div>
        ${statement && /^https:\/\//.test(statement.url) ? `<a class="btn" href="${escapeHtml(statement.url)}" target="_blank" rel="noopener noreferrer">Open original source</a>` : ""}</header>
      ${statement ? `<details><summary>Read the full text (${statement.text.length.toLocaleString("en-GB")} characters)</summary><pre class="doc">${escapeHtml(statement.text)}</pre></details>` : ""}
    </section>
    <section class="card">
      <header class="card-head"><div><h2>4 · Derived features</h2><p class="muted">${Object.keys(packet.derived_features).length} indicators computed from the series above.</p></div></header>
      <div class="evidence">${Object.entries(packet.derived_features).map(([key, value]) => {
        const meta = data.info.features.find((f) => f.key === key);
        return `<div class="evidence-item" title="${escapeHtml(meta?.description ?? key)}"><span class="eyebrow">${escapeHtml(meta?.label ?? key)}</span><span class="num">${fmtFeature(meta, value)}</span></div>`;
      }).join("")}</div>
    </section>
    ${promptTab ? `<section class="card">
      <header class="card-head"><div><h2>Anonymised prompt sent to the model</h2><p class="muted">Dates, years, month names and chair names are stripped before inference.</p></div>
        <div class="segmented" role="group" aria-label="Prompt version">${promptVersions.map((v) => `<button data-prompt="${v}" class="${v === promptTab ? "on" : ""}">Prompt ${v}</button>`).join("")}</div></header>
      <pre class="doc">${escapeHtml(detail.prompts[promptTab] ?? "")}</pre>
    </section>` : ""}`;
}

export function renderAudit(): string {
  const data = activeBank();
  if (!data || !data.meetings.length) return `<p class="empty">No dataset available for this bank.</p>`;
  const meeting = selectedMeeting(data)!;
  return `
  <div class="page-head">
    <div>
      <h1>Point-in-time audit</h1>
      <p class="lede">The forensic file for every meeting: the exact data, vintages and document the model could see, and nothing published later.</p>
    </div>
  </div>
  <div class="audit-layout">${meetingList(data, meeting)}<div class="audit-detail">${detailPane(data, meeting)}</div></div>`;
}

export function downloadPacket(): void {
  const data = activeBank();
  if (!data) return;
  const meeting = selectedMeeting(data);
  const detail = meeting && state.detail[detailKey(data.info.code, meeting.meeting_id)];
  if (!meeting || !detail) return;
  const blob = new Blob([JSON.stringify(detail.packet, null, 2)], { type: "application/json" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `${data.info.code}-${meeting.meeting_id}-${meeting.decision_date}.json`;
  link.click();
  URL.revokeObjectURL(link.href);
}
