import { api } from "./api";
import { renderConfusionMatrix, renderTimelineSvg } from "./charts";
import "./styles.css";
import type {
  EvaluationResponse,
  MeetingDetailResponse,
  ModelMetrics,
  RateDirection,
  StateResponse,
} from "./types";

interface AppState {
  evaluation: EvaluationResponse | null;
  pipeline: StateResponse | null;
  selectedModelKey: string;
  useSharedComparison: boolean;
  selectedMeetingId: string | null;
  meetingDetail: MeetingDetailResponse | null;
  promptTab: "v1" | "v2";
  error: string | null;
}

const state: AppState = {
  evaluation: null,
  pipeline: null,
  selectedModelKey: "",
  useSharedComparison: false,
  selectedMeetingId: null,
  meetingDetail: null,
  promptTab: "v2",
  error: null,
};

function fmtPct(v: number): string {
  return `${(v * 100).toFixed(1)}%`;
}

function modelKey(m: ModelMetrics): string {
  return `${m.round_id}::${m.model_name}`;
}

function badge(dir: RateDirection): string {
  return `<span class="badge badge-${dir}">${dir}</span>`;
}

function escapeHtml(text: string): string {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

async function selectMeeting(meetingId: string): Promise<void> {
  state.selectedMeetingId = meetingId;
  render();
  try {
    state.meetingDetail = await api.getMeetingDetail(meetingId);
  } catch (err) {
    state.error = err instanceof Error ? err.message : String(err);
  }
  render();
}

function render(): void {
  const root = document.getElementById("app");
  if (!root) return;

  const ev = state.evaluation;
  const models = state.useSharedComparison && ev?.shared_comparison.length
    ? ev.shared_comparison
    : ev?.models ?? [];

  if (!state.selectedModelKey && models.length) {
    const llm = models.find((m) => m.round_id !== "baseline");
    state.selectedModelKey = modelKey(llm ?? models[0]);
  }
  const activeModel = models.find((m) => modelKey(m) === state.selectedModelKey) ?? models[0] ?? null;

  const bestModel = [...models].sort((a, b) => b.direction_accuracy - a.direction_accuracy)[0] ?? null;
  const runState = state.pipeline?.run_state ?? {};
  const statusText = runState.status ?? "idle";
  const progressText = runState.total_meetings
    ? `${runState.completed_meetings ?? 0}/${runState.total_meetings}`
    : `${ev?.total_meetings ?? 0} meetings`;
  const totalTokens = Object.values(state.pipeline?.token_summary ?? {}).reduce(
    (acc, t) => acc + t.input_tokens + t.output_tokens,
    0,
  );

  const activeErrorAnalysis = ev?.error_analysis.find(
    (e) => activeModel && `${e.round_id}::${e.model_name}` === modelKey(activeModel),
  );

  root.innerHTML = `
    <div class="shell">
      <header class="topbar">
        <div class="brand">
          <h1>FOMC Point-in-Time Rate Predictor</h1>
          <p>Zero Look-Ahead Bias · ALFRED Vintages + Anonymized Isolated Codex Inference</p>
        </div>
        <div class="status-pills">
          <span class="pill">
            <span class="dot ${statusText === "running" ? "running" : ""}"></span>
            Pipeline: ${escapeHtml(statusText)} (${progressText})
          </span>
          <span class="pill">Active Round: ${escapeHtml(runState.round_id ?? "evaluated")}</span>
          <span class="pill">Tokens Logged: ${totalTokens.toLocaleString()}</span>
        </div>
      </header>

      ${state.error ? `<div class="card" style="border-color:var(--red);">Error: ${escapeHtml(state.error)}</div>` : ""}

      <section class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Meetings (2015–2025)</div>
          <div class="kpi-value">${ev?.total_meetings ?? 0}</div>
          <div class="kpi-sub">Cutoff = decision_date − 1d</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Top Direction Accuracy</div>
          <div class="kpi-value">${bestModel ? fmtPct(bestModel.direction_accuracy) : "—"}</div>
          <div class="kpi-sub">${bestModel ? escapeHtml(`${bestModel.round_id} / ${bestModel.model_name}`) : "No models"}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Selected Macro-F1</div>
          <div class="kpi-value">${activeModel ? activeModel.macro_f1.toFixed(3) : "—"}</div>
          <div class="kpi-sub">Exact BPS: ${activeModel ? fmtPct(activeModel.exact_bps_accuracy) : "—"}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Selected Brier / Log-Loss</div>
          <div class="kpi-value">${activeModel ? activeModel.brier_score.toFixed(3) : "—"}</div>
          <div class="kpi-sub">Log-Loss: ${activeModel ? activeModel.log_loss.toFixed(3) : "—"}</div>
        </div>
      </section>

      <section class="card">
        <div class="card-header">
          <h2 class="card-title">Model & Round Comparison</h2>
          <div class="controls">
            <button id="toggle-full" class="${!state.useSharedComparison ? "active" : ""}">All Evaluated</button>
            <button id="toggle-shared" class="${state.useSharedComparison ? "active" : ""}">
              Shared Set (${ev?.shared_meeting_ids.length ?? 0})
            </button>
          </div>
        </div>
        <table class="data-table">
          <thead>
            <tr>
              <th>Round</th>
              <th>Model</th>
              <th>Meetings</th>
              <th>Dir Accuracy</th>
              <th>Exact BPS</th>
              <th>Macro-F1</th>
              <th>Brier</th>
              <th>Log-Loss</th>
            </tr>
          </thead>
          <tbody>
            ${
              models.length
                ? models
                    .map(
                      (m) => `
                  <tr class="clickable-row" data-model-key="${escapeHtml(modelKey(m))}" style="${
                    activeModel && modelKey(activeModel) === modelKey(m)
                      ? "background:rgba(56,189,248,0.12);"
                      : ""
                  }">
                    <td>${escapeHtml(m.round_id)}</td>
                    <td><strong>${escapeHtml(m.model_name)}</strong></td>
                    <td class="num">${m.total_meetings}</td>
                    <td class="num">${fmtPct(m.direction_accuracy)}</td>
                    <td class="num">${fmtPct(m.exact_bps_accuracy)}</td>
                    <td class="num">${m.macro_f1.toFixed(3)}</td>
                    <td class="num">${m.brier_score.toFixed(3)}</td>
                    <td class="num">${m.log_loss.toFixed(3)}</td>
                  </tr>`,
                    )
                    .join("")
                : `<tr><td colspan="8" class="empty-state">No model results evaluated yet.</td></tr>`
            }
          </tbody>
        </table>
      </section>

      <section class="card">
        <div class="card-header">
          <h2 class="card-title">Interactive Target Rate Timeline & Predictions (Click any meeting)</h2>
          <div class="controls">
            <select id="model-select">
              ${models
                .map(
                  (m) =>
                    `<option value="${escapeHtml(modelKey(m))}" ${
                      modelKey(m) === state.selectedModelKey ? "selected" : ""
                    }>${escapeHtml(m.round_id)} — ${escapeHtml(m.model_name)}</option>`,
                )
                .join("")}
            </select>
          </div>
        </div>
        ${renderTimelineSvg(ev?.timeline ?? [], state.selectedModelKey, state.selectedMeetingId)}
        <div class="legend">
          <span>Dot fill: Actual (${badge("hike")} ${badge("hold")} ${badge("cut")})</span>
          <span>Outer ring: Green = Correct Direction · Red = Miss</span>
        </div>
      </section>

      <section class="grid-2">
        <div class="card">
          <div class="card-header">
            <h2 class="card-title">Confusion Matrix (${activeModel ? escapeHtml(`${activeModel.round_id} / ${activeModel.model_name}`) : "—"})</h2>
          </div>
          ${activeModel ? renderConfusionMatrix(activeModel) : `<div class="empty-state">Select a model</div>`}
        </div>
        <div class="card">
          <div class="card-header">
            <h2 class="card-title">Error Analysis Slices</h2>
          </div>
          ${
            activeErrorAnalysis
              ? `<div class="slice-list">
                  ${Object.entries(activeErrorAnalysis.slices)
                    .map(
                      ([name, slice]) => `
                      <div class="slice-box">
                        <div class="kpi-label">${escapeHtml(name.replaceAll("_", " "))}</div>
                        <div style="font-family:var(--mono);font-size:1.1rem;font-weight:700;margin-top:4px;">
                          ${slice.direction_error_count}/${slice.total_meetings} dir err
                        </div>
                        <div class="kpi-sub">${slice.exact_bps_error_count} exact bps err</div>
                      </div>`,
                    )
                    .join("")}
                 </div>`
              : `<div class="empty-state">No error slices available.</div>`
          }
        </div>
      </section>

      <section class="card">
        <div class="card-header">
          <h2 class="card-title">Point-in-Time Audit Inspector</h2>
          <div class="controls">
            <select id="meeting-select">
              ${(ev?.timeline ?? [])
                .map(
                  (pt) =>
                    `<option value="${pt.meeting_id}" ${
                      pt.meeting_id === state.selectedMeetingId ? "selected" : ""
                    }>${pt.meeting_id} · ${pt.decision_date} (${pt.actual_direction.toUpperCase()} ${pt.actual_delta_bps}bps)</option>`,
                )
                .join("")}
            </select>
            <button id="tab-v1" class="${state.promptTab === "v1" ? "active" : ""}">Prompt v1</button>
            <button id="tab-v2" class="${state.promptTab === "v2" ? "active" : ""}">Prompt v2</button>
          </div>
        </div>
        ${renderAuditInspector()}
      </section>
    </div>
  `;

  document.getElementById("toggle-full")?.addEventListener("click", () => {
    state.useSharedComparison = false;
    render();
  });
  document.getElementById("toggle-shared")?.addEventListener("click", () => {
    state.useSharedComparison = true;
    render();
  });
  document.getElementById("model-select")?.addEventListener("change", (e) => {
    state.selectedModelKey = (e.target as HTMLSelectElement).value;
    render();
  });
  document.getElementById("meeting-select")?.addEventListener("change", (e) => {
    void selectMeeting((e.target as HTMLSelectElement).value);
  });
  document.getElementById("tab-v1")?.addEventListener("click", () => {
    state.promptTab = "v1";
    render();
  });
  document.getElementById("tab-v2")?.addEventListener("click", () => {
    state.promptTab = "v2";
    render();
  });
  document.querySelectorAll<HTMLElement>("tr[data-model-key]").forEach((row) => {
    row.addEventListener("click", () => {
      state.selectedModelKey = row.dataset.modelKey ?? "";
      render();
    });
  });
  document.querySelectorAll<SVGElement>(".timeline-node").forEach((node) => {
    node.addEventListener("click", () => {
      const id = node.dataset.meetingId;
      if (id) void selectMeeting(id);
    });
  });
}

function renderAuditInspector(): string {
  const detail = state.meetingDetail;
  if (!detail) {
    return `<div class="empty-state">Select a meeting from the timeline or dropdown to inspect its ALFRED vintages and anonymized prompt.</div>`;
  }
  const { packet, prompts, predictions } = detail;
  const latestVintages = Object.values(
    packet.macro_vintages.reduce<Record<string, typeof packet.macro_vintages[number]>>((acc, pt) => {
      if (!acc[pt.series_id] || pt.obs_date > acc[pt.series_id].obs_date) {
        acc[pt.series_id] = pt;
      }
      return acc;
    }, {}),
  );

  return `
    <div class="audit-grid">
      <div>
        <div class="pred-card">
          <div><strong>${packet.meeting_id}</strong> · Decision: <code>${packet.decision_date}</code> · Cutoff: <code>${packet.cutoff_date}</code></div>
          <div style="margin-top:6px;">
            Ground Truth: ${badge(packet.ground_truth.direction)}
            <code>${packet.ground_truth.delta_bps} bps</code>
            (${packet.ground_truth.prev_lower.toFixed(2)}–${packet.ground_truth.prev_upper.toFixed(2)}% →
            ${packet.ground_truth.target_lower.toFixed(2)}–${packet.ground_truth.target_upper.toFixed(2)}%)
          </div>
          <div class="kpi-sub" style="margin-top:4px;">
            ALFRED vintage_date = ${escapeHtml(packet.audit.macro_vintage_date ?? packet.cutoff_date)} ·
            Pre target obs = ${escapeHtml(packet.audit.pre_target_obs_date ?? "—")} ·
            Post target obs = ${escapeHtml(packet.audit.post_target_obs_date ?? "—")}
          </div>
        </div>

        <h3 style="font-size:0.88rem;margin:12px 0 6px;">ALFRED Vintage Macro & Market Inputs (<= cutoff)</h3>
        <table class="data-table">
          <thead><tr><th>Series</th><th>Obs Date</th><th>Vintage Date</th><th>Value</th></tr></thead>
          <tbody>
            ${latestVintages
              .map(
                (v) =>
                  `<tr><td>${escapeHtml(v.series_id)}</td><td class="num">${v.obs_date}</td><td class="num">${v.vintage_date}</td><td class="num">${v.value}</td></tr>`,
              )
              .join("")}
            ${packet.market_series
              .map(
                (m) =>
                  `<tr><td>${escapeHtml(m.series_id)}</td><td class="num">${m.obs_date}</td><td class="num">${m.vintage_date ?? "—"}</td><td class="num">${m.value}</td></tr>`,
              )
              .join("")}
          </tbody>
        </table>

        <h3 style="font-size:0.88rem;margin:14px 0 6px;">Model Predictions (${predictions.length})</h3>
        ${predictions
          .map(
            (p) => `
            <div class="pred-card">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <span><strong>${escapeHtml(p.round_id)} / ${escapeHtml(p.model_name)}</strong></span>
                <span>${badge(p.direction)} <code>${p.delta_bps} bps</code> · conf ${p.confidence.toFixed(2)}</span>
              </div>
              <div class="kpi-sub" style="margin-top:4px;">Drivers: ${escapeHtml(p.key_drivers.join(" · "))}</div>
              <div style="font-size:0.82rem;margin-top:6px;color:#cbd5e1;">${escapeHtml(p.reasoning)}</div>
            </div>`,
          )
          .join("")}
      </div>

      <div>
        <h3 style="font-size:0.88rem;margin:0 0 8px;">Anonymized Prompt Sent to Isolated Predictor (${state.promptTab})</h3>
        <div class="prompt-box">${escapeHtml(prompts[state.promptTab])}</div>
      </div>
    </div>
  `;
}

async function bootstrap(): Promise<void> {
  try {
    const [evaluation, pipeline] = await Promise.all([api.getEvaluation(), api.getState()]);
    state.evaluation = evaluation;
    state.pipeline = pipeline;
    if (evaluation.timeline.length && !state.selectedMeetingId) {
      const interesting =
        evaluation.timeline.find((t) => t.actual_direction !== "hold") ?? evaluation.timeline[0];
      await selectMeeting(interesting.meeting_id);
    } else {
      render();
    }
  } catch (err) {
    state.error = err instanceof Error ? err.message : String(err);
    render();
  }

  api.subscribeState((nextPipeline) => {
    state.pipeline = nextPipeline;
    void api.getEvaluation().then((ev) => {
      state.evaluation = ev;
      render();
    });
  });
}

void bootstrap();
