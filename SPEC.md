# FOMC Rate Decision Predictor — Technical Specification (`SPEC.md`)

## 1. Problem Statement & Core Invariant (Challenge #6)
Predict historical Federal Open Market Committee (FOMC) federal funds target rate decisions across the 2015–2025 window (~88–93 meetings spanning tightening, pause, and easing cycles) using **strictly point-in-time information available prior to each meeting's decision date**.

### Strict Point-in-Time (Anti-Leakage) Invariants
1. **Decision & Cutoff Dates:** For every meeting with official announcement date `decision_date` ($T$), `cutoff_date = decision_date - 1 calendar day` (or prior business day; strictly `< decision_date`).
2. **Macro Vintages (ALFRED):** Every macroeconomic series (`CPIAUCSL`, `CPILFESL`, `PCEPILFE`, `UNRATE`, `PAYEMS`, `GDPC1`) is queried at `vintage_date = cutoff_date` via `https://alfred.stlouisfed.org/graph/alfredgraph.csv?id={series_id}&vintage_date={cutoff_date}`. All observations must satisfy `obs_date <= cutoff_date`. Subsequent statistical revisions are never visible.
3. **Daily Financial Market Series (ALFRED):** `EFFR`, `DFF`, `DGS2`, `DGS10`, `T10Y2Y`, `VIXCLS`, and `BAA10Y` use `vintage_date = cutoff_date` and `obs_date <= cutoff_date`. FRED supplies `DFEDTARU` and `DFEDTARL` for ground truth.
4. **FOMC Textual Guidance:** Only the official FOMC statement from the immediately preceding meeting (`prev_decision_date < decision_date`, `prev_decision_date <= cutoff_date`) is visible. Current meeting statements, minutes, or post-decision SEP projections are strictly forbidden.
5. **Temporal Anonymization:** Prompts sent to the isolated LLM predictor must strip all 4-digit years (`1990`–`2029`), explicit month names (English and Spanish), explicit calendar dates, and Fed Chair names that leak the era. All timestamps are mapped to relative offsets (`Meeting M-042`, `t - 1d`, `t - 30d`, `Prev Meeting`).
6. **Runtime Isolation:** The LLM predictor executes via `codex exec` in a clean empty temporary directory with `--sandbox read-only --ephemeral --skip-git-repo-check --ignore-user-config --output-schema schemas/prediction_schema.json`, preventing access to workspace files, git history, or web search.

---

## 2. Hexagonal Architecture (`src/fed_pred/`)

### 2.1 `domain/` (Zero external I/O, zero pandas/sklearn/httpx/subprocess imports)
- `exceptions.py`: `FedPredError`, `LeakageViolationError`, `DataFetchError`, `PredictionError`.
- `models.py`: Immutable frozen dataclasses & enums:
  - `RateDirection(str, Enum)`: `HIKE = "hike"`, `HOLD = "hold"`, `CUT = "cut"`.
  - `MacroVintagePoint(series_id, obs_date, vintage_date, value)`.
  - `MarketObservation(series_id, obs_date, value, vintage_date)`.
  - `RateDecision(decision_date, target_upper, target_lower, prev_upper, prev_lower, delta_bps, direction)`.
  - `StatementRef(meeting_date, url, text)`.
  - `FomcMeetingPacket(meeting_id, decision_date, cutoff_date, ground_truth, prev_statement, macro_vintages, market_series, derived_features, audit)`.
  - `PredictionResult(meeting_id, model_name, round_id, direction, delta_bps, confidence, key_drivers, reasoning, prompt_hash, latency_ms, input_tokens, cached_input_tokens, output_tokens, decision_date, prompt_version)`.
  - `EvaluationMetrics(model_name, round_id, total_meetings, direction_accuracy, exact_bps_accuracy, macro_f1, brier_score, log_loss, confusion_matrix, per_class)`.
- `leakage_guard.py`: Pure validation functions asserting `cutoff_date < decision_date`, `obs_date <= cutoff_date`, `vintage_date <= cutoff_date`, `prev_statement.meeting_date < decision_date`, and regex verification of anonymized prompts (no `199\d|20[0-2]\d`, no English/Spanish month names, no Fed Chair names). Raises `LeakageViolationError` on any violation.
- `anonymizer.py`: Pure deterministic prompt builder turning a `FomcMeetingPacket` into an anonymized macro + market + previous-statement briefing (`Round 1` baseline prompt and `Round 2+` enhanced quantitative-regime + forward-guidance prompt), plus regex/text scrubber for statement bodies.
- `metrics.py`: Pure Python computation of Direction Accuracy, Exact BPS Accuracy, Macro-F1, Confusion Matrix (`hike`/`hold`/`cut`), multi-class Brier Score, and Log-Loss (using calibrated probability distribution derived from predicted class + confidence).

### 2.2 `application/` (Depends ONLY on `domain/` and `application/ports.py`)
- `ports.py`: `Protocol` interfaces:
  - `FedCalendarRepository` (fetch FOMC meeting dates & statement URLs/texts)
  - `MacroVintageRepository` (fetch ALFRED macro and market series at `vintage_date`)
  - `MarketSeriesRepository` (fetch FRED daily target bounds)
  - `PacketRepository` (save/load `data/pit/fomc_packets.json`)
  - `RatePredictor` (predict `PredictionResult` for a `FomcMeetingPacket`)
  - `PredictionCheckpointStore` (append/load `artifacts/predictions_cache.jsonl`)
  - `EvaluationRepository` (save/load `results/evaluation.json`, `results/error_analysis.json`, `results/run_state.json`)
- `use_cases.py`:
  - `BuildPointInTimeDataset`: Orchestrates fetching, computing ground truth (`delta_bps` from `DFEDTARU`/`DFEDTARL` midpoint before vs after `decision_date`), extracting point-in-time derived features (YoY, 3m/6m deltas, 2s10s slope, real rate proxy, VIX, credit spread), enforcing `leakage_guard`, and persisting packets.
  - `RunQuantitativeBaselines`: Evaluates `always_hold`, `spread_2y_effr`, and `taylor_rule`.
  - `RunIsolatedAgentPredictor`: Runs the LLM predictor across meetings with persistent JSONL checkpointing, quota-aware throttling/backoff, and live `run_state.json` updates.
  - `EvaluateAndAnalyzeErrors`: Computes full metrics for each model and round, reports their common meetings in `shared_meeting_ids` and their metrics in `shared_comparison`, slices errors by regime, and writes `results/evaluation.json`.

### 2.3 `infrastructure/` (Concrete Adapters)
- `fed_scraper.py`: Scrapes `fomccalendars.htm` (2021–2025) and `fomchistoricalYYYY.htm` (2015–2020) plus statement HTML pages, caching raw HTML under `data/raw/fed/`.
- `alfred_fred_client.py`: Fetches ALFRED vintage CSVs and FRED daily CSVs with retry/backoff and disk caching under `data/raw/alfred/` and `data/raw/fred/`.
- `baselines.py`: Deterministic implementations of `always_hold`, `spread_2y_effr`, and `taylor_rule`.
- `codex_predictor.py`: Invokes `codex exec` in an isolated temp dir (`/tmp/fed_pred_isolated_*`) with `--sandbox read-only --ephemeral --skip-git-repo-check --ignore-user-config --output-schema`, parses JSONL usage/errors, handles HTTP 429 / rate-limit exponential backoff, and tracks token usage.
- `storage.py`: Atomic JSON/JSONL file repositories for packets, checkpoints, run state, and evaluation outputs.

### 2.4 `entrypoints/`
- `cli.py`: Commands `build-dataset`, `run-baselines`, `run-predictor`, `evaluate`, `serve`.
- `api.py`: FastAPI server exposing:
  - `GET /api/health`
  - `GET /api/state` (live pipeline state & quota telemetry)
  - `GET /api/evaluation` (metrics, model comparison, confusion matrices, timeline predictions)
  - `GET /api/meetings` and `GET /api/meetings/{meeting_id}` (full point-in-time audit: `cutoff_date`, ALFRED vintages, FRED observations, anonymized prompt, ground truth, and model predictions)
  - `GET /api/stream` (Server-Sent Events streaming `run_state.json` updates in real time)

---

## 3. Frontend (`frontend/`)
Vite + TypeScript + modular CSS dashboard connected to FastAPI (`/api/*` via Vite proxy or direct URL):
1. **Live Pipeline & Quota Status Bar:** Current phase, completed/total meetings, active model, token usage, SSE live indicator.
2. **KPI & Model Comparison Table:** Accuracy, Exact BPS Accuracy, Macro-F1, Brier Score, Log-Loss across all baselines and LLM Rounds (`round_1`, `round_2`, etc.).
3. **Interactive Timeline Chart (SVG):** Target Fed Funds rate (effective midpoint) vs. actual decisions and per-model predicted directions/rates across 2015–2025, clickable by meeting.
4. **Confusion Matrix & Error Analysis Panel:** Interactive 3x3 matrix (`cut`, `hold`, `hike`) per model + turning-point breakdown.
5. **Point-in-Time Audit Inspector:** Inspect any meeting `M-xxx` showing `decision_date`, `cutoff_date`, ALFRED macro and market snapshots at the exact cutoff vintage, FRED target bounds used for ground truth, the exact anonymized prompt sent to Codex, and each model's reasoning & `key_drivers`.

---

## 4. Acceptance Criteria (Definition of Done)
1. `pytest` passes 100%, including strict anti-leakage tests (timestamps, vintages, anonymized prompts, and domain-layer purity AST/import checks).
2. `SPEC.md`, `AGENTS.md`, and `PRESENTACION.md` (3-minute Spanish presentation script) are complete.
3. At least 2 complete iterative LLM research rounds (`round_1` and `round_2`) executed with documented error analysis and hypothesis-driven improvements, compared against 3 deterministic baselines.
4. `frontend/` builds cleanly (`npm run build`), and both FastAPI backend and Vite frontend server run in background and return HTTP 200 on `curl` verification.
