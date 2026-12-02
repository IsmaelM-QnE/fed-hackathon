# Central Bank Intelligence — Fed & ECB Point-in-Time Rate Decisions (Challenge #6)

**Team:** César and Ismael.

End-to-end hexagonal Python + TypeScript platform that explains and audits central-bank rate decisions using only information available the day before each meeting. It covers the Federal Reserve (89 FOMC meetings) and the European Central Bank (88 Governing Council meetings), 2015–2025, with **strict zero look-ahead bias**.

This is a historical backtest, not a live forecast: the dataset ends in December 2025.

## What it shows

| Section | Question it answers |
|---|---|
| **Overview** | What did each model expect and what did the bank do? One card per bank with the full cut / hold / hike distribution. |
| **Macro dashboard** | What is driving rates? Indicators grouped by inflation, labour, growth, financial conditions and policy stance, as published at the cutoff. |
| **AI analysis** | Why did the model make that call? Its reasoning, the drivers it cited, rule-based cross-checks and the snapshot it was given. |
| **Backtesting** | Is it reliable? Metrics, model comparison on the same meetings, timeline, confusion matrix, calibration and turning points. |
| **Point-in-time audit** | How do we know there is no leakage? Per-meeting file with checks, series vintages, previous statement, anonymised prompt and JSON download. |

## Results

| Bank | Model | Meetings | Direction accuracy | Macro-F1 |
|---|---|---|---|---|
| Fed | `always_hold` | 89 | 65.2% | 0.263 |
| Fed | `spread_2y_effr` | 89 | 51.7% | 0.520 |
| Fed | `taylor_rule` | 89 | 29.2% | 0.229 |
| Fed | `gpt-6-luna` round 1 | 89 | 73.0% | 0.661 |
| Fed | `gpt-6-luna` round 2 (partial) | 45 | 57.8% | 0.568 |
| ECB | `always_hold` | 88 | 76.1% | 0.288 |
| ECB | `spread_3m_dfr` | 88 | 78.4% | 0.405 |
| ECB | `taylor_rule` | 88 | 26.1% | 0.292 |

Round 2 covers only 45 meetings; compare it with round 1 on the shared set (66.7% vs 57.8%), not on the full sample.

## Key Guarantees (Zero Look-Ahead Bias)
- **Strict Cutoff (`cutoff_date = decision_date - 1 day`):** Every input is anchored before the announcement.
- **ALFRED Point-in-Time Vintages:** Every macro and market series is fetched with `vintage_date = cutoff_date` and verified `obs_date <= cutoff_date`.
- **Preceding Statement Only:** Only the official statement from meeting `t - 1` is visible.
- **Temporal Anonymization (Fed):** Prompts strip 4-digit years, English/Spanish month names, calendar dates and Fed Chair names.
- **Isolated Execution:** LLM inference runs via `codex exec` in an empty temporary directory with `--sandbox read-only --ephemeral --skip-git-repo-check --ignore-user-config --output-schema schemas/prediction_schema.json`.
- **No backfilling:** A series with no vintage at the cutoff, or whose latest observation is stale, is left empty rather than replaced with revised data.

## Data

| Bank | Policy rate (label) | Series | Sources |
|---|---|---|---|
| Fed | Target range (`DFEDTARU`, `DFEDTARL`) | `CPIAUCSL`, `CPILFESL`, `PCEPILFE`, `UNRATE`, `PAYEMS`, `GDPC1`, `EFFR`, `DFF`, `DGS2`, `DGS10`, `T10Y2Y`, `VIXCLS`, `BAA10Y` | ALFRED, FRED, federalreserve.gov |
| ECB | Deposit facility rate (`ECBDFR`) | HICP headline and core, unemployment, real GDP, 3-month interbank rate, 10-year yield, EUR/USD | ALFRED, FRED, ecb.europa.eu |

Stored as flat files: `data/pit/{fomc,ecb}_packets.json`, `artifacts/*predictions_cache.jsonl`, `results/` (Fed) and `results/ecb/`. Raw downloads are cached in `data/raw/` (git-ignored).

**Known ECB limits:** no LLM predictions yet (the anonymizer is Fed-only, so `--bank ecb run-predictor` fails on purpose); unemployment is available in 39 of 88 meetings, the 3-month rate and 10-year yield in 64, GDP in 78.

## Architecture
- `src/fed_pred/domain/`: Pure Python models, `leakage_guard`, `anonymizer`, `features`, `ecb_features`, `metrics` and `banks` (one `BankProfile` per central bank). Zero I/O or infrastructure imports.
- `src/fed_pred/application/`: Ports (`Protocol`) and bank-agnostic use cases.
- `src/fed_pred/infrastructure/`: Fed and ECB scrapers, ALFRED/FRED client, baselines per bank, isolated Codex predictor with JSONL checkpointing, atomic storage.
- `src/fed_pred/entrypoints/`: CLI (`fed-pred --bank {fed,ecb}`) and FastAPI backend (`/api/banks`, and `?bank=` on every endpoint).
- `frontend/`: Vite + TypeScript dashboard with ECharts (SVG renderer), light and dark themes.

## Quickstart
```bash
# 0. One-time setup (Python 3.11+)
python3 -m venv .venv && .venv/bin/pip install -e .

# 1. Run the test suite (anti-leakage and domain-purity tests included)
.venv/bin/pytest -q

# 2. Launch backend and frontend, then open http://127.0.0.1:5173
.venv/bin/uvicorn fed_pred.entrypoints.api:app --host 127.0.0.1 --port 8000
cd frontend && npm install && npm run dev

# 3. Optional: rebuild data (add --bank ecb for the ECB)
.venv/bin/fed-pred build-dataset
.venv/bin/fed-pred run-baselines
.venv/bin/fed-pred evaluate

# 4. Optional, Fed only: run or resume the isolated Codex predictor (needs the codex CLI)
.venv/bin/fed-pred run-predictor --round-id round_1 --model gpt-6-luna --prompt-version v1
```

The committed data is enough for the demo: steps 3 and 4 are not needed to run the dashboard.

See [SPEC.md](SPEC.md), [AGENTS.md](AGENTS.md), and [PRESENTACION.md](PRESENTACION.md) for full architecture, agent governance, and the presentation script.
