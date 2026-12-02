import type { BankCode, BankData, MeetingDetailResponse, MeetingSummary } from "./types";

export type ViewId = "overview" | "macro" | "analysis" | "backtesting" | "audit";

export interface AppState {
  loading: boolean;
  error: string | null;
  banks: Partial<Record<BankCode, BankData>>;
  bankOrder: BankCode[];
  bank: BankCode;
  view: ViewId;
  /** Selected meeting per bank; shared by Macro, AI Analysis and Audit so they stay in step. */
  meetingId: Partial<Record<BankCode, string>>;
  featureKey: Partial<Record<BankCode, string>>;
  modelKey: Partial<Record<BankCode, string>>;
  sharedOnly: boolean;
  metric: "direction_accuracy" | "exact_bps_accuracy" | "macro_f1" | "brier_score";
  auditFilter: "all" | "cut" | "hold" | "hike" | "turning";
  promptTab: "v1" | "v2";
  detail: Partial<Record<string, MeetingDetailResponse>>;
}

export const state: AppState = {
  loading: true,
  error: null,
  banks: {},
  bankOrder: [],
  bank: "fed",
  view: "overview",
  meetingId: {},
  featureKey: {},
  modelKey: {},
  sharedOnly: false,
  metric: "direction_accuracy",
  auditFilter: "all",
  promptTab: "v1",
  detail: {},
};

let renderer: () => void = () => undefined;

export function onRender(fn: () => void): void {
  renderer = fn;
}

export function update(patch: Partial<AppState>): void {
  Object.assign(state, patch);
  renderer();
}

export function activeBank(): BankData | undefined {
  return state.banks[state.bank];
}

export function latestMeeting(data: BankData): MeetingSummary | undefined {
  return data.meetings[data.meetings.length - 1];
}

export function selectedMeeting(data: BankData): MeetingSummary | undefined {
  const id = state.meetingId[data.info.code];
  return data.meetings.find((m) => m.meeting_id === id) ?? latestMeeting(data);
}

export function detailKey(bank: BankCode, meetingId: string): string {
  return `${bank}:${meetingId}`;
}

export function navigate(view: ViewId, bank?: BankCode, meetingId?: string): void {
  const code = bank ?? state.bank;
  window.location.hash = `/${view}/${code}${meetingId ? `/${meetingId}` : ""}`;
}

/** First hike or cut after a hold or a move the other way; mirrors use_cases._turning_points. */
export function turningPoints(meetings: MeetingSummary[]): Set<string> {
  const result = new Set<string>();
  let previous = "hold";
  for (const meeting of meetings) {
    const direction = meeting.ground_truth.direction;
    if (direction !== "hold" && previous !== direction) result.add(meeting.meeting_id);
    previous = direction;
  }
  return result;
}
