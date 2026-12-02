from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from fed_pred.domain.models import (
    FomcMeetingPacket, MacroVintagePoint, MarketObservation, PredictionResult,
    RateDecision, RateDirection, StatementRef,
)
from fed_pred.entrypoints.api import create_app
from fed_pred.infrastructure.storage import (
    JsonEvaluationRepository, JsonlPredictionCheckpointStore, JsonPacketRepository,
)


def _sample_packet() -> FomcMeetingPacket:
    return FomcMeetingPacket(
        meeting_id="M-001",
        decision_date=date(2024, 9, 18),
        cutoff_date=date(2024, 9, 17),
        ground_truth=RateDecision(
            decision_date=date(2024, 9, 18),
            target_upper=5.0,
            target_lower=4.75,
            prev_upper=5.5,
            prev_lower=5.25,
            delta_bps=-50,
            direction=RateDirection.CUT,
        ),
        prev_statement=StatementRef(
            meeting_date=date(2024, 7, 31),
            url="https://example.org/prev",
            text="Inflation has eased somewhat.",
        ),
        macro_vintages=(
            MacroVintagePoint("CPIAUCSL", date(2024, 8, 1), date(2024, 9, 17), 314.1),
        ),
        market_series=(
            MarketObservation("DGS2", date(2024, 9, 17), 3.6, date(2024, 9, 17)),
        ),
        derived_features={"dgs2": 3.6, "effr_level": 5.33},
        audit={"macro_vintage_date": "2024-09-17"},
    )


def test_api_endpoints_serve_evaluation_and_audit(tmp_path: Path) -> None:
    packet = _sample_packet()
    JsonPacketRepository(tmp_path / "data/pit/fomc_packets.json").save([packet])
    checkpoints = JsonlPredictionCheckpointStore(tmp_path / "artifacts/predictions_cache.jsonl")
    checkpoints.append(
        PredictionResult(
            meeting_id="M-001",
            model_name="gpt-6-luna",
            round_id="round_1",
            direction=RateDirection.CUT,
            delta_bps=-25,
            confidence=0.8,
            key_drivers=("disinflation",),
            reasoning="Cooling inflation supports a cut.",
            prompt_hash="abc",
            latency_ms=100,
            decision_date=date(2024, 9, 18),
            prompt_version="v1",
        )
    )
    eval_repo = JsonEvaluationRepository(tmp_path / "results")
    eval_repo.save_evaluation({"total_meetings": 1, "models": [], "shared_meeting_ids": ["M-001"], "shared_comparison": [], "timeline": []})
    eval_repo.save_error_analysis({"models": []})
    eval_repo.save_run_state({"status": "completed", "completed_meetings": 1, "total_meetings": 1})

    client = TestClient(create_app(tmp_path))
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/state").json()["run_state"]["status"] == "completed"
    assert client.get("/api/evaluation").json()["total_meetings"] == 1
    meetings = client.get("/api/meetings").json()["meetings"]
    assert len(meetings) == 1
    assert meetings[0]["meeting_id"] == "M-001"
    detail = client.get("/api/meetings/M-001").json()
    assert detail["packet"]["cutoff_date"] == "2024-09-17"
    assert "Meeting M-001" in detail["prompts"]["v1"]
    assert "2024" not in detail["prompts"]["v1"]
    assert len(detail["predictions"]) == 1
    assert client.get("/api/meetings/M-999").status_code == 404
