import type { ModelMetrics, RateDirection, TimelinePoint } from "./types";

const DIR_COLOR: Record<RateDirection, string> = {
  hike: "#f97316",
  hold: "#38bdf8",
  cut: "#22c55e",
};

export function renderTimelineSvg(
  timeline: TimelinePoint[],
  selectedModelKey: string,
  selectedMeetingId: string | null,
): string {
  if (!timeline.length) {
    return `<div class="empty-state">No timeline data yet. Run dataset build & evaluation.</div>`;
  }

  const width = 960;
  const height = 280;
  const pad = { top: 24, right: 24, bottom: 38, left: 48 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const rates = timeline.map((p) => p.actual_target_midpoint);
  const maxRate = Math.max(6, ...rates);
  const minRate = 0;

  const xAt = (idx: number) =>
    pad.left + (timeline.length === 1 ? plotW / 2 : (idx / (timeline.length - 1)) * plotW);
  const yAt = (rate: number) =>
    pad.top + plotH - ((rate - minRate) / (maxRate - minRate || 1)) * plotH;

  // Step path for actual target midpoint
  let stepPath = "";
  timeline.forEach((pt, idx) => {
    const x = xAt(idx).toFixed(1);
    const y = yAt(pt.actual_target_midpoint).toFixed(1);
    if (idx === 0) {
      stepPath += `M ${x} ${y}`;
    } else {
      const prevY = yAt(timeline[idx - 1].actual_target_midpoint).toFixed(1);
      stepPath += ` L ${x} ${prevY} L ${x} ${y}`;
    }
  });

  // Y grid ticks
  const yTicks = [0, 1, 2, 3, 4, 5, 6].filter((t) => t <= Math.ceil(maxRate));
  const grid = yTicks
    .map((tick) => {
      const y = yAt(tick).toFixed(1);
      return `
        <line x1="${pad.left}" y1="${y}" x2="${width - pad.right}" y2="${y}" stroke="rgba(148,163,184,0.16)" stroke-dasharray="3,3" />
        <text x="${pad.left - 8}" y="${Number(y) + 4}" text-anchor="end" fill="#94a3b8" font-size="11">${tick.toFixed(1)}%</text>
      `;
    })
    .join("");

  // X year labels
  const seenYears = new Set<string>();
  const xLabels = timeline
    .map((pt, idx) => {
      const yr = pt.decision_date.slice(0, 4);
      if (seenYears.has(yr)) return "";
      seenYears.add(yr);
      return `<text x="${xAt(idx).toFixed(1)}" y="${height - 12}" text-anchor="middle" fill="#94a3b8" font-size="11">${yr}</text>`;
    })
    .join("");

  // Dots for meetings + predictions
  const dots = timeline
    .map((pt, idx) => {
      const x = xAt(idx).toFixed(1);
      const y = yAt(pt.actual_target_midpoint).toFixed(1);
      const pred = pt.predictions.find((p) => `${p.round_id}::${p.model_name}` === selectedModelKey);
      const isSelected = pt.meeting_id === selectedMeetingId;
      const actualColor = DIR_COLOR[pt.actual_direction];
      const match = pred ? pred.direction === pt.actual_direction : null;
      const ring =
        match === null
          ? ""
          : `<circle cx="${x}" cy="${y}" r="${isSelected ? 8 : 6.5}" fill="none" stroke="${
              match ? "#22c55e" : "#ef4444"
            }" stroke-width="${isSelected ? 2.5 : 1.6}" opacity="0.9" />`;
      return `
        <g class="timeline-node" data-meeting-id="${pt.meeting_id}" style="cursor:pointer">
          ${ring}
          <circle cx="${x}" cy="${y}" r="${isSelected ? 4.8 : 3.2}" fill="${actualColor}" />
          <title>${pt.meeting_id} (${pt.decision_date}) | Actual: ${pt.actual_direction.toUpperCase()} (${pt.actual_delta_bps} bps) -> ${pt.actual_target_midpoint.toFixed(2)}%${
            pred ? ` | Pred: ${pred.direction.toUpperCase()} (${pred.delta_bps} bps, conf ${pred.confidence.toFixed(2)})` : ""
          }</title>
        </g>
      `;
    })
    .join("");

  return `
    <svg viewBox="0 0 ${width} ${height}" class="timeline-svg" role="img" aria-label="FOMC Target Rate Timeline">
      ${grid}
      ${xLabels}
      <path d="${stepPath}" fill="none" stroke="#60a5fa" stroke-width="2" />
      ${dots}
    </svg>
  `;
}

export function renderConfusionMatrix(model: ModelMetrics): string {
  const dirs: RateDirection[] = ["cut", "hold", "hike"];
  const maxVal = Math.max(
    1,
    ...dirs.flatMap((a) => dirs.map((p) => model.confusion_matrix[a]?.[p] ?? 0)),
  );
  const rows = dirs
    .map((actual) => {
      const cells = dirs
        .map((pred) => {
          const val = model.confusion_matrix[actual]?.[pred] ?? 0;
          const intensity = (val / maxVal) * 0.55;
          const isDiag = actual === pred;
          const bg = isDiag
            ? `rgba(34, 197, 94, ${0.12 + intensity})`
            : val > 0
              ? `rgba(239, 68, 68, ${0.1 + intensity})`
              : "rgba(30, 41, 59, 0.5)";
          return `<td style="background:${bg};" class="cm-cell">${val}</td>`;
        })
        .join("");
      return `<tr><th class="cm-row-head">Actual ${actual.toUpperCase()}</th>${cells}</tr>`;
    })
    .join("");

  return `
    <table class="cm-table">
      <thead>
        <tr>
          <th></th>
          <th>Pred CUT</th>
          <th>Pred HOLD</th>
          <th>Pred HIKE</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}
