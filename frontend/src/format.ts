import type {
  BankInfo, FeatureMeta, GroundTruth, ModelMetrics, PredictionRecord, RateDirection,
} from "./types";

export const DIRECTIONS: RateDirection[] = ["cut", "hold", "hike"];

export function escapeHtml(text: string): string {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function fmtPct(v: number, decimals = 1): string {
  return `${(v * 100).toFixed(decimals)}%`;
}

const DATE_FMT = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", year: "numeric", timeZone: "UTC" });
const MONTH_FMT = new Intl.DateTimeFormat("en-GB", { month: "short", year: "numeric", timeZone: "UTC" });

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  return DATE_FMT.format(new Date(`${iso}T00:00:00Z`));
}

export function fmtMonth(iso: string): string {
  return MONTH_FMT.format(new Date(`${iso}T00:00:00Z`));
}

export function fmtBps(bps: number): string {
  if (bps === 0) return "0 bps";
  return `${bps > 0 ? "+" : "−"}${Math.abs(bps)} bps`;
}

export function fmtFeature(meta: FeatureMeta | undefined, value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const decimals = meta?.decimals ?? 2;
  const body = Math.abs(value).toFixed(decimals);
  const sign = value < 0 ? "−" : "";
  switch (meta?.unit) {
    case "%": return `${sign}${body}%`;
    case "pp": return `${value > 0 ? "+" : sign}${body} pp`;
    case "k": return `${sign}${body}K`;
    default: return `${sign}${body}`;
  }
}

/** Signed change between two readings, in the feature's own unit (pp for percentages). */
export function fmtFeatureDelta(meta: FeatureMeta | undefined, delta: number | null): string {
  if (delta === null || !Number.isFinite(delta)) return "—";
  const decimals = meta?.decimals ?? 2;
  if (Math.abs(delta) < 0.5 * 10 ** -decimals) return "unchanged";
  const body = Math.abs(delta).toFixed(decimals);
  const sign = delta > 0 ? "+" : "−";
  const unit = meta?.unit === "%" || meta?.unit === "pp" ? " pp" : meta?.unit === "k" ? "K" : "";
  return `${sign}${body}${unit}`;
}

export function fmtRate(bank: BankInfo, upper: number, lower: number): string {
  if (bank.rate_kind === "single" || upper === lower) return `${upper.toFixed(2)}%`;
  return `${lower.toFixed(2)}–${upper.toFixed(2)}%`;
}

export function rateAfter(bank: BankInfo, truth: GroundTruth): string {
  return fmtRate(bank, truth.target_upper, truth.target_lower);
}

export function rateBefore(bank: BankInfo, truth: GroundTruth): string {
  return fmtRate(bank, truth.prev_upper, truth.prev_lower);
}

export function midpoint(upper: number, lower: number): number {
  return (upper + lower) / 2;
}

const MODEL_LABELS: Record<string, string> = {
  always_hold: "Always hold",
  spread_2y_effr: "2Y − EFFR spread",
  spread_3m_dfr: "3M − DFR spread",
  taylor_rule: "Taylor rule",
};

export function isBaseline(item: { round_id: string }): boolean {
  return item.round_id === "baseline";
}

export function modelKey(item: { round_id: string; model_name: string }): string {
  return `${item.round_id}::${item.model_name}`;
}

export function modelLabel(item: { round_id: string; model_name: string }): string {
  if (isBaseline(item)) {
    return MODEL_LABELS[item.model_name] ?? item.model_name.replaceAll("_", " ");
  }
  return `AI · ${item.model_name} · ${item.round_id.replaceAll("_", " ")}`;
}

/** The headline model for a bank: the AI round with most coverage, else the most accurate baseline. */
export function primaryModel(models: ModelMetrics[]): ModelMetrics | null {
  if (!models.length) return null;
  const ai = models.filter((m) => !isBaseline(m)).sort((a, b) => b.total_meetings - a.total_meetings);
  if (ai.length) return ai[0];
  return [...models].sort((a, b) => b.direction_accuracy - a.direction_accuracy)[0];
}

/** Mirrors domain/metrics.class_probabilities: confidence on the call, remainder split evenly. */
export function classProbabilities(pred: PredictionRecord): Record<RateDirection, number> {
  const rest = (1 - pred.confidence) / 2;
  return {
    cut: pred.direction === "cut" ? pred.confidence : rest,
    hold: pred.direction === "hold" ? pred.confidence : rest,
    hike: pred.direction === "hike" ? pred.confidence : rest,
  };
}

export function directionBadge(direction: RateDirection): string {
  return `<span class="dir dir-${direction}">${direction.toUpperCase()}</span>`;
}

export function verdictBadge(correct: boolean): string {
  return correct
    ? `<span class="verdict verdict-ok"><span aria-hidden="true">✓</span> Correct</span>`
    : `<span class="verdict verdict-bad"><span aria-hidden="true">✕</span> Incorrect</span>`;
}

export function probabilityBars(probs: Record<RateDirection, number>, call?: RateDirection): string {
  return `<div class="prob">${DIRECTIONS.map((d) => `
    <div class="prob-row${d === call ? " prob-call" : ""}">
      <span class="prob-label">${d.toUpperCase()}</span>
      <span class="prob-track"><span class="prob-fill prob-${d}" style="width:${(probs[d] * 100).toFixed(1)}%"></span></span>
      <span class="prob-value">${fmtPct(probs[d], 0)}</span>
    </div>`).join("")}</div>`;
}

/** Tiny inline trend line for a tile; a single series, so it needs no axis or legend. */
export function sparkline(values: Array<number | null>, width = 120, height = 32): string {
  const points = values.map((v, i) => ({ v, i })).filter((p): p is { v: number; i: number } => p.v !== null);
  if (points.length < 2) return `<svg class="spark" width="${width}" height="${height}" aria-hidden="true"></svg>`;
  const min = Math.min(...points.map((p) => p.v));
  const max = Math.max(...points.map((p) => p.v));
  const span = max - min || 1;
  const x = (i: number): number => 2 + (i / (values.length - 1)) * (width - 6);
  const y = (v: number): number => height - 3 - ((v - min) / span) * (height - 6);
  const path = points.map((p, n) => `${n ? "L" : "M"}${x(p.i).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ");
  const last = points[points.length - 1];
  return `<svg class="spark" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-hidden="true">
    <path d="${path}" fill="none" stroke="var(--series-1)" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"/>
    <circle cx="${x(last.i).toFixed(1)}" cy="${y(last.v).toFixed(1)}" r="2.5" fill="var(--series-1)" stroke="var(--surface)" stroke-width="1.5"/>
  </svg>`;
}

export interface RateOutcome {
  label: string;
  probability: number;
  isCall: boolean;
  isCurrent: boolean;
  isActual: boolean;
}

/**
 * Probability per resulting policy-rate level, FedWatch-style. The model states one move and a
 * confidence; the remainder is split evenly between the two other directions, placed one 25 bp
 * step away from the current rate (the same split domain/metrics uses for the Brier score).
 */
export function rateOutcomes(bank: BankInfo, truth: GroundTruth, pred: PredictionRecord): RateOutcome[] {
  const probs = classProbabilities(pred);
  const moves: Record<RateDirection, number> = { cut: -25, hold: 0, hike: 25 };
  moves[pred.direction] = pred.delta_bps;
  const byMove = new Map<number, number>();
  for (const direction of DIRECTIONS) {
    byMove.set(moves[direction], (byMove.get(moves[direction]) ?? 0) + probs[direction]);
  }
  if (!byMove.has(truth.delta_bps)) byMove.set(truth.delta_bps, 0);
  return [...byMove.entries()].sort((a, b) => a[0] - b[0]).map(([bps, probability]) => ({
    label: fmtRate(bank, truth.prev_upper + bps / 100, truth.prev_lower + bps / 100),
    probability,
    isCall: bps === pred.delta_bps,
    isCurrent: bps === 0,
    isActual: bps === truth.delta_bps,
  }));
}

export function rateBars(outcomes: RateOutcome[]): string {
  return `<div class="ratebars" role="img" aria-label="Probability by resulting policy rate">${outcomes.map((o) => `
    <div class="ratebar${o.isCall ? " ratebar-call" : ""}">
      <span class="ratebar-value">${fmtPct(o.probability, 0)}</span>
      <span class="ratebar-track"><span class="ratebar-fill" style="height:${Math.max(o.probability * 100, 1).toFixed(1)}%"></span></span>
      <span class="ratebar-label">${o.label}</span>
      <span class="ratebar-tags">${[
        o.isCurrent ? "current" : "", o.isCall ? "model call" : "", o.isActual ? "decided" : "",
      ].filter(Boolean).join(" · ") || "&nbsp;"}</span>
    </div>`).join("")}</div>`;
}

/** Plain-language size of a move, so "0 bps" is never read as a probability. */
export function fmtMove(bps: number): string {
  return bps === 0 ? "no change" : fmtBps(bps);
}
