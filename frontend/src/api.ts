import type {
  BankCode, BanksResponse, EvaluationResponse, MeetingDetailResponse, MeetingsResponse, StateResponse,
} from "./types";

async function fetchJson<T>(url: string): Promise<T> {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(`API error ${response.status} on ${url}`);
  }
  return (await response.json()) as T;
}

const q = (bank: BankCode): string => `bank=${encodeURIComponent(bank)}`;

export const api = {
  getBanks: () => fetchJson<BanksResponse>("/api/banks"),
  getState: (bank: BankCode) => fetchJson<StateResponse>(`/api/state?${q(bank)}`),
  getEvaluation: (bank: BankCode) => fetchJson<EvaluationResponse>(`/api/evaluation?${q(bank)}`),
  getMeetings: (bank: BankCode) => fetchJson<MeetingsResponse>(`/api/meetings?${q(bank)}`),
  getMeetingDetail: (bank: BankCode, meetingId: string) =>
    fetchJson<MeetingDetailResponse>(`/api/meetings/${encodeURIComponent(meetingId)}?${q(bank)}`),
};
