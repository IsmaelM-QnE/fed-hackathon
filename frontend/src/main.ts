import { api } from "./api";
import { disposeCharts } from "./charts";
import { escapeHtml, fmtDate } from "./format";
import { detailKey, navigate, onRender, selectedMeeting, state, update } from "./store";
import type { AppState, ViewId } from "./store";
import "./styles.css";
import type { BankCode, BankData } from "./types";
import { renderAnalysis } from "./views/analysis";
import { downloadPacket, renderAudit } from "./views/audit";
import { mountBacktesting, renderBacktesting } from "./views/backtesting";
import { mountMacro, renderMacro } from "./views/macro";
import { renderOverview } from "./views/overview";

const NAV: Array<{ id: ViewId; label: string; hint: string }> = [
  { id: "overview", label: "Overview", hint: "Latest calls" },
  { id: "macro", label: "Macro dashboard", hint: "Economic indicators" },
  { id: "analysis", label: "AI analysis", hint: "Why the model called it" },
  { id: "backtesting", label: "Backtesting", hint: "Track record" },
  { id: "audit", label: "Point-in-time audit", hint: "Data traceability" },
];

const VIEWS: Record<ViewId, { render: () => string; mount?: () => void }> = {
  overview: { render: renderOverview },
  macro: { render: renderMacro, mount: mountMacro },
  analysis: { render: renderAnalysis },
  backtesting: { render: renderBacktesting, mount: mountBacktesting },
  audit: { render: renderAudit },
};

function applyTheme(theme: string | null): void {
  if (theme === "dark" || theme === "light") document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
}

function currentTheme(): "dark" | "light" {
  const stamped = document.documentElement.dataset.theme;
  if (stamped === "dark" || stamped === "light") return stamped;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function shell(content: string): string {
  const banks = state.bankOrder.map((code) => state.banks[code]).filter((b): b is BankData => Boolean(b));
  const active = state.banks[state.bank];
  const perBank = state.view !== "overview";
  return `
  <div class="app">
    <aside class="sidebar">
      <div class="brand">
        <span class="brand-mark" aria-hidden="true"></span>
        <div><div class="brand-name">Central Bank Intelligence</div><div class="brand-sub">Explainable, auditable rate calls</div></div>
      </div>
      <nav class="nav" aria-label="Sections">
        ${NAV.map((item) => `<a class="nav-item${item.id === state.view ? " on" : ""}" href="#/${item.id}/${state.bank}">
          <span>${item.label}</span><span class="nav-hint">${item.hint}</span></a>`).join("")}
      </nav>
      <div class="sidebar-foot">
        <div class="eyebrow">Coverage</div>
        ${banks.map((b) => `<div class="cover"><b>${escapeHtml(b.info.name)}</b><span>${b.info.meetings} meetings · to ${fmtDate(b.info.last_decision)}</span></div>`).join("")}
      </div>
    </aside>
    <div class="main">
      <header class="topbar">
        <div class="segmented bank-switch${perBank ? "" : " is-idle"}" role="group" aria-label="Central bank">
          ${banks.map((b) => `<button data-bank="${b.info.code}" class="${perBank && b.info.code === state.bank ? "on" : ""}">${escapeHtml(b.info.name)}</button>`).join("")}
        </div>
        <div class="topbar-right">
          ${perBank && active ? `<span class="muted">${escapeHtml(active.info.body)} · ${escapeHtml(active.info.rate_label)}</span>` : `<span class="muted">Both banks</span>`}
          <button class="btn btn-quiet" id="theme-toggle" aria-label="Switch colour theme">${currentTheme() === "dark" ? "Light mode" : "Dark mode"}</button>
        </div>
      </header>
      <main class="content">
        ${state.error ? `<div class="notice notice-bad"><b>Something went wrong.</b> ${escapeHtml(state.error)}</div>` : ""}
        ${content}
      </main>
    </div>
  </div>`;
}

function render(): void {
  const root = document.getElementById("app");
  if (!root) return;
  disposeCharts();
  const scrollY = window.scrollY;
  if (state.loading) {
    root.innerHTML = `<div class="boot">Loading central bank data…</div>`;
    return;
  }
  if (!state.bankOrder.length) {
    root.innerHTML = `<div class="boot">${escapeHtml(state.error ?? "No central bank data available.")}</div>`;
    return;
  }
  const view = VIEWS[state.view];
  root.innerHTML = shell(view.render());
  view.mount?.();
  window.scrollTo(0, scrollY);
}

async function ensureDetail(): Promise<void> {
  if (state.view !== "audit") return;
  const data = state.banks[state.bank];
  const meeting = data && selectedMeeting(data);
  if (!data || !meeting) return;
  const key = detailKey(data.info.code, meeting.meeting_id);
  if (state.detail[key]) return;
  try {
    const detail = await api.getMeetingDetail(data.info.code, meeting.meeting_id);
    update({ detail: { ...state.detail, [key]: detail } });
  } catch (error) {
    update({ error: error instanceof Error ? error.message : String(error) });
  }
}

function applyRoute(): void {
  const [, view, bank, meetingId] = window.location.hash.split("/");
  const patch: Partial<AppState> = { error: null };
  patch.view = NAV.some((item) => item.id === view) ? (view as ViewId) : "overview";
  if (bank && state.bankOrder.includes(bank as BankCode)) patch.bank = bank as BankCode;
  const code = patch.bank ?? state.bank;
  if (meetingId && state.banks[code]?.meetings.some((m) => m.meeting_id === meetingId)) {
    patch.meetingId = { ...state.meetingId, [code]: meetingId };
  }
  const viewChanged = patch.view !== state.view;
  update(patch);
  if (viewChanged) window.scrollTo(0, 0);
  void ensureDetail();
}

function on<T extends HTMLElement>(event: Event, selector: string): T | null {
  return event.target instanceof Element ? event.target.closest<T>(selector) : null;
}

document.addEventListener("click", (event) => {
  const bank = on<HTMLElement>(event, "[data-bank]");
  if (bank) return navigate(state.view === "overview" ? "macro" : state.view, bank.dataset.bank as BankCode);
  const feature = on<HTMLElement>(event, "[data-feature]");
  if (feature) return update({ featureKey: { ...state.featureKey, [state.bank]: feature.dataset.feature! } });
  const shared = on<HTMLButtonElement>(event, "[data-shared]");
  if (shared && !shared.disabled) return update({ sharedOnly: shared.dataset.shared === "1" });
  const filter = on<HTMLElement>(event, "[data-filter]");
  if (filter) return update({ auditFilter: filter.dataset.filter as AppState["auditFilter"] });
  const prompt = on<HTMLElement>(event, "[data-prompt]");
  if (prompt) return update({ promptTab: prompt.dataset.prompt as AppState["promptTab"] });
  const row = on<HTMLElement>(event, "[data-meeting]");
  if (row) return navigate("audit", state.bank, row.dataset.meeting);
  if (on(event, "#download-packet")) return downloadPacket();
  if (on(event, "#theme-toggle")) {
    const next = currentTheme() === "dark" ? "light" : "dark";
    localStorage.setItem("cbi-theme", next);
    applyTheme(next);
    return render();
  }
  return undefined;
});

document.addEventListener("change", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLSelectElement)) return;
  if (target.id === "meeting-select") navigate(state.view, state.bank, target.value);
  if (target.id === "model-select") update({ modelKey: { ...state.modelKey, [state.bank]: target.value } });
  if (target.id === "metric-select") update({ metric: target.value as AppState["metric"] });
});

async function loadBank(info: BankData["info"]): Promise<BankData> {
  const [meetings, evaluation, pipeline] = await Promise.all([
    api.getMeetings(info.code),
    api.getEvaluation(info.code),
    api.getState(info.code).catch(() => null),
  ]);
  return { info, meetings: meetings.meetings, evaluation, pipeline };
}

async function boot(): Promise<void> {
  applyTheme(localStorage.getItem("cbi-theme"));
  onRender(render);
  render();
  try {
    const { banks } = await api.getBanks();
    const loaded = await Promise.all(banks.map(loadBank));
    state.banks = Object.fromEntries(loaded.map((b) => [b.info.code, b]));
    state.bankOrder = loaded.map((b) => b.info.code);
    state.bank = state.bankOrder[0] ?? "fed";
  } catch (error) {
    state.error = error instanceof Error ? error.message : String(error);
  }
  state.loading = false;
  window.addEventListener("hashchange", applyRoute);
  applyRoute();
}

void boot();
