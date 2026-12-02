# FOMC Point-in-Time Rate Decision Predictor (Challenge #6)

End-to-end hexagonal Python + TypeScript system for predicting historical Federal Open Market Committee (FOMC) federal funds target rate decisions (2015–2025) with **strict zero look-ahead bias**.

## Key Guarantees (Zero Look-Ahead Bias)
- **Strict Cutoff (`cutoff_date = decision_date - 1 day`):** Every input is anchored before the meeting announcement.
- **ALFRED Point-in-Time Vintages:** Both macroeconomic series (`CPIAUCSL`, `CPILFESL`, `PCEPILFE`, `UNRATE`, `PAYEMS`, `GDPC1`) and daily market series (`EFFR`, `DFF`, `DGS2`, `DGS10`, `T10Y2Y`, `VIXCLS`, `BAA10Y`) are fetched from ALFRED with `vintage_date = cutoff_date` and verified `obs_date <= cutoff_date`.
- **Preceding Statement Only:** Only the official FOMC statement from meeting `t - 1` is visible (`prev_date < decision_date`).
- **Temporal Anonymization:** Prompts strip all 4-digit calendar years (`1990`–`2029`), English/Spanish month names, calendar dates, and Fed Chair names, converting timestamps into relative offsets (`Meeting M-042`, `t-1d`).
- **Isolated Execution:** LLM inference runs via `codex exec` inside an empty temporary directory with `--sandbox read-only --ephemeral --skip-git-repo-check --ignore-user-config --output-schema schemas/prediction_schema.json`.

## Architecture
- `src/fed_pred/domain/`: Pure Python models, `leakage_guard`, `anonymizer`, `features`, and `metrics` (zero I/O or infrastructure imports).
- `src/fed_pred/application/`: Ports (`Protocol`) and use cases (`BuildPointInTimeDataset`, `RunQuantitativeBaselines`, `RunIsolatedAgentPredictor`, `EvaluateAndAnalyzeErrors`).
- `src/fed_pred/infrastructure/`: Federal Reserve scraper, ALFRED/FRED client, quantitative baselines (`always_hold`, `spread_2y_effr`, `taylor_rule`), isolated Codex predictor with JSONL checkpointing and exponential backoff, and atomic storage.
- `src/fed_pred/entrypoints/`: CLI (`fed-pred`) and FastAPI REST + SSE dashboard backend (`api.py`).
- `frontend/`: Interactive Vite + TypeScript dashboard (KPIs, model comparison, SVG rate timeline, confusion matrix, error analysis, and point-in-time audit inspector).

## Quickstart
```bash
# 1. Run test suite (including strict anti-leakage & domain-purity AST tests)
.venv/bin/pytest -q

# 2. Build point-in-time dataset & run baselines
.venv/bin/fed-pred build-dataset
.venv/bin/fed-pred run-baselines
.venv/bin/fed-pred evaluate

# 3. Run or resume isolated Codex predictor round (checkpointed in artifacts/predictions_cache.jsonl)
.venv/bin/fed-pred run-predictor --round-id round_1 --model gpt-6-luna --prompt-version v1

# 4. Launch FastAPI backend & Vite frontend
.venv/bin/uvicorn fed_pred.entrypoints.api:app --host 127.0.0.1 --port 8000
cd frontend && npm install && npm run dev
```

See [SPEC.md](SPEC.md), [AGENTS.md](AGENTS.md), and [PRESENTACION.md](PRESENTACION.md) for full architecture, agent governance, and presentation script.
