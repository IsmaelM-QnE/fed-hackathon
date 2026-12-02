export type RateDirection = "cut" | "hold" | "hike";

export interface ModelMetrics {
  model_name: string;
  round_id: string;
  total_meetings: number;
  direction_accuracy: number;
  exact_bps_accuracy: number;
  macro_f1: number;
  brier_score: number;
  log_loss: number;
  confusion_matrix: Record<RateDirection, Record<RateDirection, number>>;
  per_class: Record<RateDirection, { precision: number; recall: number; f1: number; support: number }>;
}

export interface PredictionRecord {
  meeting_id: string;
  model_name: string;
  round_id: string;
  direction: RateDirection;
  delta_bps: number;
  confidence: number;
  key_drivers: string[];
  reasoning: string;
  prompt_hash: string;
  latency_ms: number;
  input_tokens: number;
  cached_input_tokens: number;
  output_tokens: number;
  decision_date?: string | null;
  prompt_version?: string | null;
}

export interface TimelinePoint {
  meeting_id: string;
  decision_date: string;
  actual_direction: RateDirection;
  actual_delta_bps: number;
  actual_target_midpoint: number;
  predictions: PredictionRecord[];
}

export interface ErrorSlice {
  total_meetings: number;
  direction_error_count: number;
  exact_bps_error_count: number;
  errors: Array<{
    meeting_id: string;
    actual_direction: RateDirection;
    predicted_direction: RateDirection;
    actual_delta_bps: number;
    predicted_delta_bps: number;
  }>;
}

export interface ModelErrorAnalysis {
  round_id: string;
  model_name: string;
  slices: Record<string, ErrorSlice>;
}

export interface EvaluationResponse {
  total_meetings: number;
  models: ModelMetrics[];
  shared_meeting_ids: string[];
  shared_comparison: ModelMetrics[];
  timeline: TimelinePoint[];
  error_analysis: ModelErrorAnalysis[];
}

export interface StateResponse {
  run_state: {
    round_id?: string;
    model_name?: string;
    prompt_version?: string;
    status?: string;
    completed_meetings?: number;
    total_meetings?: number;
    last_meeting_id?: string | null;
    token_usage?: {
      input_tokens: number;
      cached_input_tokens: number;
      output_tokens: number;
    };
  };
  checkpoint_counts: Array<{ round_id: string; model_name: string; count: number }>;
  token_summary: Record<
    string,
    { input_tokens: number; cached_input_tokens: number; output_tokens: number; count: number }
  >;
}

export interface MacroVintagePoint {
  series_id: string;
  obs_date: string;
  vintage_date: string;
  value: number;
}

export interface MarketObservation {
  series_id: string;
  obs_date: string;
  value: number;
  vintage_date?: string | null;
}

export interface MeetingDetailResponse {
  packet: {
    meeting_id: string;
    decision_date: string;
    cutoff_date: string;
    ground_truth: {
      decision_date: string;
      target_upper: number;
      target_lower: number;
      prev_upper: number;
      prev_lower: number;
      delta_bps: number;
      direction: RateDirection;
    };
    prev_statement: {
      meeting_date: string;
      url: string;
      text: string;
    } | null;
    macro_vintages: MacroVintagePoint[];
    market_series: MarketObservation[];
    derived_features: Record<string, number | null>;
    audit: Record<string, string>;
  };
  prompts: Partial<Record<"v1" | "v2", string>>;
  predictions: PredictionRecord[];
}

export type BankCode = "fed" | "ecb";
export type FeatureGroup = "inflation" | "labour" | "growth" | "financial" | "policy";
export type FeatureUnit = "%" | "pp" | "k" | "index" | "level";

export interface FeatureMeta {
  key: string;
  label: string;
  group: FeatureGroup;
  unit: FeatureUnit;
  decimals: number;
  series: string[];
  description: string;
}

export interface SeriesMeta {
  id: string;
  label: string;
  kind: string;
  source: string;
}

export interface BankInfo {
  code: BankCode;
  name: string;
  body: string;
  region: string;
  rate_label: string;
  rate_kind: "range" | "single";
  meetings: number;
  first_decision: string | null;
  last_decision: string | null;
  has_ai: boolean;
  data_notes: string[];
  features: FeatureMeta[];
  series: SeriesMeta[];
}

export interface BanksResponse {
  banks: BankInfo[];
}

export type GroundTruth = MeetingDetailResponse["packet"]["ground_truth"];

export interface MeetingSummary {
  meeting_id: string;
  decision_date: string;
  cutoff_date: string;
  ground_truth: GroundTruth;
  derived_features: Record<string, number | null>;
  audit: Record<string, string>;
  predictions: PredictionRecord[];
  prev_statement_date?: string | null;
}

export interface MeetingsResponse {
  meetings: MeetingSummary[];
}

/** Everything the UI needs for one central bank, loaded once per session. */
export interface BankData {
  info: BankInfo;
  meetings: MeetingSummary[];
  evaluation: EvaluationResponse;
  pipeline: StateResponse | null;
}
