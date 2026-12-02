import type { EvaluationResponse, MeetingDetailResponse, StateResponse } from "./types";

async function fetchJson<T>(url: string): Promise<T> {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(`API error ${response.status} on ${url}`);
  }
  return (await response.json()) as T;
}

export const api = {
  getState: () => fetchJson<StateResponse>("/api/state"),
  getEvaluation: () => fetchJson<EvaluationResponse>("/api/evaluation"),
  getMeetingDetail: (meetingId: string) =>
    fetchJson<MeetingDetailResponse>(`/api/meetings/${encodeURIComponent(meetingId)}`),
  subscribeState: (onState: (state: StateResponse) => void): EventSource => {
    const source = new EventSource("/api/stream");
    source.addEventListener("state", (event) => {
      try {
        const parsed = JSON.parse((event as MessageEvent).data) as StateResponse;
        onState(parsed);
      } catch {
        // ignore malformed heartbeat
      }
    });
    return source;
  },
};
