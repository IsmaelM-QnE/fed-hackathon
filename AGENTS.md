# Engineering & Quant Guidelines (`AGENTS.md`)

## Roles & Multi-Agent Governance
- **Quant Researcher & Orchestrator (Antigravity):** Designs hypotheses, point-in-time feature sets, leakage guarantees, baseline benchmarks, error analysis, prompt engineering iterations, and verifies acceptance criteria.
- **Quant Engineer (Codex CLI — `gpt-6.2-sol`):** Implements production-quality Python & TypeScript code, enforces Clean Code and Hexagonal Architecture, writes unit/integration tests.
- **Code & Leakage Reviewer (Codex CLI — `codex exec review`):** Performs adversarial code reviews on diffs/commits to detect temporal leakage, domain-layer coupling, or missing edge-case guards.
- **Isolated FOMC Predictor (Codex CLI — `gpt-6-luna`):** Executes per-meeting inference in an isolated empty directory with `--sandbox read-only --ephemeral --skip-git-repo-check --ignore-user-config --output-schema schemas/prediction_schema.json`.

## Coding Standards (Mandatory)
1. **Hexagonal Architecture (Ports & Adapters)** in `src/fed_pred/`:
   - `domain/`: Pure Python domain models (`dataclasses`), business rules, `leakage_guard`, `anonymizer`, and `metrics`. **No I/O, no HTTP calls, no subprocesses, no `pandas`, `sklearn`, `httpx`, `fastapi`, or `infrastructure` imports.**
   - `application/`: Use cases (`BuildPointInTimeDataset`, `RunQuantitativeBaselines`, `RunIsolatedAgentPredictor`, `EvaluateAndAnalyzeErrors`) depending **only** on `domain/` and `application/ports.py` (`Protocol` interfaces).
   - `infrastructure/`: Concrete adapters (Fed scraper, ALFRED/FRED macro fetcher, baseline rules, isolated Codex predictor, JSON/JSONL repositories).
   - `entrypoints/`: Thin CLI (`cli.py`) and FastAPI REST+SSE server (`api.py`) wiring dependencies together.
2. **Clean Code:**
   - Small, single-purpose functions with early returns and explicit type hints (`from __future__ import annotations`).
   - Dependency injection via constructors; no hidden global mutable state.
   - Custom domain exceptions (`LeakageViolationError`, `DataFetchError`, `PredictionError`).
   - Clear docstrings explaining *why* and invariants, not trivial *what*.
   - Keep functions focused, DRY, and easy to test in isolation.
3. **Strict Anti-Leakage Invariant (Challenge #6):**
   - For every meeting with `decision_date`, `cutoff_date = decision_date - 1 day`.
   - Every macro vintage query must use `vintage_date = cutoff_date` (ALFRED), and every observation date must satisfy `obs_date <= cutoff_date`.
   - Only the FOMC statement from meeting `t - 1` (`prev_date < decision_date`) is visible.
   - Prompts passed to the LLM predictor must be anonymized (no 4-digit years `199\d|20\d{2}`, no English/Spanish month names, no Fed Chair names) and executed in an isolated empty directory with `--sandbox read-only --ephemeral --ignore-user-config`.
4. **Testing Rules (`pytest`):**
   - Every PR/phase must pass `.venv/bin/pytest -q`.
   - Mandatory tests in `tests/test_no_leakage.py`:
     - Fails if any observation date or vintage date `> cutoff_date`.
     - Fails if any anonymized prompt contains a 4-digit year (`1990`–`2029`), explicit month name, or Fed Chair name.
     - Fails if any file under `src/fed_pred/domain/` imports forbidden modules (`os`, `pathlib`, `subprocess`, `httpx`, `urllib`, `requests`, `pandas`, `sklearn`, `fastapi`, `fed_pred.infrastructure`, `fed_pred.entrypoints`, `fed_pred.application`).
   - Mandatory unit tests for metrics, baselines, anonymizer, and checkpoint resume logic.
5. **Quota & Rate-Limit Governance (5h Codex Window):**
   - Always persist predictions per meeting immediately to `artifacts/predictions_cache.jsonl` before moving to the next meeting; never re-run already cached `(round_id, meeting_id, model_name)` keys.
   - Use sequential or tightly bounded execution (`concurrency=1` or `2` max) for `codex exec` to prevent 429 bursts.
   - On `429` or rate-limit errors, apply exponential backoff (e.g., 10s, 20s, 40s, 80s) without discarding completed checkpoints.
   - Track token consumption in `results/run_state.json` and reserve quota for final implementation reviews and Round 2/3 iterations.
6. **Frontend (`frontend/`):**
   - Vite + TypeScript + clean modular CSS.
   - Strongly typed interfaces matching `/api/evaluation`, `/api/state`, and `/api/meetings/{id}`.
   - Clean components for KPI cards, SVG charts (timeline, model comparison, confusion matrix), and point-in-time audit inspector.
