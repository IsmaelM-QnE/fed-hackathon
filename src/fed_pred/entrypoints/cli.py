from __future__ import annotations

import argparse
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

import httpx

from fed_pred.application.use_cases import (
    BuildPointInTimeDataset, EvaluateAndAnalyzeErrors, RunIsolatedAgentPredictor, RunQuantitativeBaselines,
)
from fed_pred.application.ports import FedCalendarRepository
from fed_pred.domain.banks import BANKS, BankProfile, get_bank
from fed_pred.domain.exceptions import FedPredError
from fed_pred.infrastructure.alfred_fred_client import AlfredFredClient
from fed_pred.infrastructure.baselines import BASELINES_BY_BANK
from fed_pred.infrastructure.codex_predictor import CodexPredictor
from fed_pred.infrastructure.ecb_scraper import EcbScraper
from fed_pred.infrastructure.fed_scraper import FedScraper
from fed_pred.infrastructure.storage import (
    JsonEvaluationRepository, JsonlPredictionCheckpointStore, JsonPacketRepository, bank_paths, file_lock,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Point-in-time FOMC rate decision backtest")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[3],
                        help="Directory containing data, artifacts, results, and schemas")
    parser.add_argument("--bank", choices=sorted(BANKS), default="fed", help="Central bank to process")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build-dataset", help="Build and validate the point-in-time meeting packets")
    commands.add_parser("run-baselines", help="Checkpoint all three quantitative baselines")
    predictor = commands.add_parser("run-predictor", help="Run or resume an isolated Codex prediction round")
    predictor.add_argument("--round-id", default="round_1")
    predictor.add_argument("--model", default="gpt-6-luna")
    predictor.add_argument("--prompt-version", choices=("v1", "v2"))
    predictor.add_argument("--max-meetings", type=int, help="Limit new predictions in this invocation")
    predictor.add_argument("--concurrency", type=int, choices=(1, 2), default=1, help="Max concurrent Codex calls (1 or 2)")
    commands.add_parser("evaluate", help="Write evaluation metrics and error slices")
    return parser


def _calendar(profile: BankProfile, client: httpx.Client, raw: Path) -> FedCalendarRepository:
    if profile.code == "ecb":
        return EcbScraper(client, raw / "ecb")
    return FedScraper(client, raw / "fed")


def _run(args: argparse.Namespace) -> str:
    root = args.root
    profile = get_bank(args.bank)
    paths = bank_paths(root, profile.code)
    packets = JsonPacketRepository(paths.packets)
    checkpoints = JsonlPredictionCheckpointStore(paths.checkpoints)
    evaluations = JsonEvaluationRepository(paths.results)
    if args.command == "build-dataset":
        raw = paths.raw
        with httpx.Client(timeout=30, follow_redirects=True) as client:
            calendar = _calendar(profile, client, raw)
            series = AlfredFredClient(
                client, raw / "alfred", raw / "fred", profile.vintage_series, profile.target_series,
                tuple(profile.sparse_series),
            )
            cutoffs = [
                stmt.meeting_date - timedelta(days=1)
                for stmt in calendar.list_statements()
                if 2015 <= stmt.meeting_date.year <= 2025
            ]
            series.prefetch_vintages(profile.vintage_series, cutoffs)
            built = BuildPointInTimeDataset(calendar, series, series, packets, profile).run()
        return f"Saved {len(built)} point-in-time packets"

    if args.command == "run-baselines":
        with file_lock(paths.run_lock):
            predictions = RunQuantitativeBaselines(packets, BASELINES_BY_BANK[profile.code], checkpoints).run()
        return f"{len(predictions)} baseline predictions available"

    if args.command == "run-predictor":
        if profile.code != "fed":
            # The prompt anonymizer only knows Fed statements and series; running it elsewhere could leak dates.
            raise FedPredError(f"The isolated predictor is not available for {profile.name} yet")
        version = args.prompt_version or ("v1" if args.round_id == "round_1" else "v2")
        predictor = CodexPredictor(args.model, root / "schemas/prediction_schema.json", version)
        with file_lock(paths.run_lock):
            predictions = RunIsolatedAgentPredictor(packets, predictor, checkpoints, evaluations).run(
                args.round_id, args.max_meetings, args.concurrency,
            )
        return f"{len(predictions)} predictions available for {args.round_id} ({args.model})"

    with file_lock(paths.evaluation_lock):
        evaluation = EvaluateAndAnalyzeErrors(packets, checkpoints, evaluations).run()
    return f"Saved evaluation and error analysis for {len(evaluation['models'])} model/round pairs"


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "run-predictor" and args.max_meetings is not None and args.max_meetings < 0:
        parser.error("--max-meetings must be nonnegative")
    try:
        message = _run(args)
    except (FedPredError, OSError) as error:
        parser.exit(1, f"Error: {error}\n")
    print(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
