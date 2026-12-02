from __future__ import annotations

import json
from dataclasses import replace
from math import log
from pathlib import Path
from unittest.mock import Mock

import pytest

from fed_pred.application.use_cases import EvaluateAndAnalyzeErrors, RunIsolatedAgentPredictor, RunQuantitativeBaselines
from fed_pred.domain.exceptions import PredictionError
from fed_pred.domain.metrics import (
    brier_score, class_probabilities, compute_evaluation_metrics, confusion_matrix, direction_accuracy,
    exact_bps_accuracy, log_loss, macro_f1,
)
from fed_pred.domain.models import EvaluationMetrics, FomcMeetingPacket, PredictionResult, RateDirection
from fed_pred.entrypoints.cli import main
from fed_pred.infrastructure.baselines import BASELINES, always_hold, spread_2y_effr, taylor_rule
from fed_pred.infrastructure.storage import JsonEvaluationRepository, JsonlPredictionCheckpointStore, JsonPacketRepository


def test_known_classification_metrics(packet: FomcMeetingPacket) -> None:
    cut = packet.ground_truth
    actual = [cut, replace(cut, direction=RateDirection.HOLD, delta_bps=0),
              replace(cut, direction=RateDirection.HIKE, delta_bps=25)]
    predictions = [
        PredictionResult("M-001", "model", "round_1", RateDirection.CUT, -25, 0.8),
        PredictionResult("M-002", "model", "round_1", RateDirection.HIKE, 25, 0.6),
        PredictionResult("M-003", "model", "round_1", RateDirection.HIKE, 25, 1.0),
    ]
    assert class_probabilities(predictions[0]) == pytest.approx({"cut": 0.8, "hold": 0.1, "hike": 0.1})
    assert direction_accuracy(actual, predictions) == pytest.approx(2 / 3)
    assert exact_bps_accuracy(actual, predictions) == pytest.approx(1 / 3)
    assert macro_f1(actual, predictions) == pytest.approx(5 / 9)
    assert confusion_matrix(actual, predictions) == {
        "cut": {"cut": 1, "hold": 0, "hike": 0},
        "hold": {"cut": 0, "hold": 0, "hike": 1},
        "hike": {"cut": 0, "hold": 0, "hike": 1},
    }
    assert brier_score(actual, predictions) == pytest.approx(1.1 / 3)
    assert log_loss(actual, predictions) == pytest.approx((-log(0.8) - log(0.2)) / 3)

    metrics = compute_evaluation_metrics(actual, predictions, "model", "round_1")
    assert metrics.total_meetings == 3
    assert metrics.per_class["hike"] == pytest.approx({"support": 1, "precision": 0.5, "recall": 1, "f1": 2 / 3})
    assert EvaluationMetrics.from_dict(metrics.to_dict()) == metrics


def test_empty_metrics_and_zero_probabilities(packet: FomcMeetingPacket) -> None:
    empty = compute_evaluation_metrics([], [], "model", "round_1")
    assert empty.total_meetings == empty.brier_score == empty.log_loss == empty.macro_f1 == 0
    wrong = PredictionResult(packet.meeting_id, "model", "round_1", RateDirection.HOLD, 0, 1.0)
    assert log_loss([packet.ground_truth], [wrong]) == pytest.approx(-log(1e-15))
    with pytest.raises(ValueError):
        direction_accuracy([packet.ground_truth], [])
    with pytest.raises(ValueError, match="confidence"):
        class_probabilities(replace(wrong, confidence=float("nan")))


@pytest.mark.parametrize("yield_value, expected", [(5.25, 25), (5.24, 0), (5, 0), (4.76, 0), (4.75, -25)])
def test_spread_rule(packet: FomcMeetingPacket, yield_value: float, expected: int) -> None:
    sample = replace(packet, derived_features={"dgs2": yield_value, "effr_level": 5})
    result = spread_2y_effr(sample)
    assert result.delta_bps == expected
    assert result.direction == RateDirection.from_delta(expected)


def test_spread_rule_handles_floating_point_threshold(packet: FomcMeetingPacket) -> None:
    sample = replace(packet, derived_features={"dgs2": 2.05, "effr_level": 1.8})
    assert spread_2y_effr(sample).delta_bps == 25


@pytest.mark.parametrize(
    "inflation, unemployment, target, expected",
    [(2, 4, 4, 0), (2, 4, 3.75, 25), (2, 5, 4, -25), (3, 5, 4, 25), (3, 5, 4.5, 0)],
)
def test_taylor_rule(packet: FomcMeetingPacket, inflation: float, unemployment: float, target: float, expected: int) -> None:
    sample = replace(packet, derived_features={"core_pce_yoy": inflation, "unrate_level": unemployment, "target_mid": target})
    assert taylor_rule(sample).delta_bps == expected


def test_baseline_missing_inputs(packet: FomcMeetingPacket) -> None:
    sample = replace(packet, derived_features={})
    assert always_hold(sample).direction == RateDirection.HOLD
    for rule in (spread_2y_effr, taylor_rule):
        result = rule(sample)
        assert result.direction == RateDirection.HOLD and result.confidence == pytest.approx(1 / 3)


def _repositories(root: Path) -> tuple[JsonPacketRepository, JsonlPredictionCheckpointStore, JsonEvaluationRepository]:
    return (
        JsonPacketRepository(root / "data/pit/fomc_packets.json"),
        JsonlPredictionCheckpointStore(root / "artifacts/predictions_cache.jsonl"),
        JsonEvaluationRepository(root / "results"),
    )


def test_resume_preserves_completed_meetings_after_failure(tmp_path: Path, meeting_packets: list[FomcMeetingPacket]) -> None:
    packets, checkpoints, evaluations = _repositories(tmp_path)
    packets.save(meeting_packets)
    predictor = Mock(model_name="model", prompt_version="v1")

    def guess(packet: FomcMeetingPacket, round_id: str) -> PredictionResult:
        return PredictionResult(packet.meeting_id, "model", round_id, RateDirection.HOLD, 0, 0.7,
                                decision_date=packet.decision_date,
                                input_tokens=100, cached_input_tokens=20, output_tokens=30)

    predictor.predict.side_effect = guess
    first = RunIsolatedAgentPredictor(packets, predictor, checkpoints, evaluations).run("round_1", max_meetings=1)
    assert [item.meeting_id for item in first] == ["M-001"]
    assert evaluations.load_run_state()["status"] == "paused"
    assert evaluations.load_run_state()["input_tokens"] == 100

    def fail_last(packet: FomcMeetingPacket, round_id: str) -> PredictionResult:
        if packet.meeting_id == "M-003":
            assert [item.meeting_id for item in checkpoints.load()] == ["M-001", "M-002"]
            assert evaluations.load_run_state()["last_meeting_id"] == "M-002"
            raise PredictionError("interrupted")
        return guess(packet, round_id)

    predictor.predict.side_effect = fail_last
    with pytest.raises(PredictionError, match="interrupted"):
        RunIsolatedAgentPredictor(packets, predictor, checkpoints, evaluations).run("round_1")
    assert evaluations.load_run_state()["status"] == "failed"

    predictor.predict.side_effect = guess
    predictor.predict.reset_mock()
    runner = RunIsolatedAgentPredictor(packets, predictor, checkpoints, evaluations)
    completed = runner.run("round_1")
    predictor.predict.assert_called_once_with(meeting_packets[-1], "round_1")
    assert [item.meeting_id for item in completed] == ["M-001", "M-002", "M-003"]
    assert evaluations.load_run_state() == {
        "phase": "run-predictor", "status": "completed", "model_name": "model", "round_id": "round_1",
        "completed_meetings": 3, "total_meetings": 3, "last_meeting_id": "M-003",
        "input_tokens": 300, "cached_input_tokens": 60, "output_tokens": 90,
    }
    assert runner.run("round_1", max_meetings=1) == completed
    predictor.predict.assert_called_once()
    assert len(runner.run("round_2", max_meetings=1)) == 1
    assert len(checkpoints.load()) == 4
    checkpoints.append(replace(completed[0], confidence=0.1))
    assert checkpoints.load()[0] == completed[0]


def test_checkpoint_rejects_mismatched_response(tmp_path: Path, meeting_packets: list[FomcMeetingPacket]) -> None:
    packets, checkpoints, evaluations = _repositories(tmp_path)
    packets.save(meeting_packets)
    predictor = Mock(model_name="model", prompt_version="v1")
    predictor.predict.return_value = always_hold(meeting_packets[0])
    with pytest.raises(PredictionError, match="different meeting, model, or round"):
        RunIsolatedAgentPredictor(packets, predictor, checkpoints, evaluations).run("round_1")
    assert checkpoints.load() == []


def test_resume_rejects_reassigned_meeting_id(tmp_path: Path, meeting_packets: list[FomcMeetingPacket]) -> None:
    packets, checkpoints, evaluations = _repositories(tmp_path)
    original, reassigned, _ = meeting_packets
    packets.save([replace(reassigned, meeting_id=original.meeting_id)])
    predictor = Mock(model_name="model", prompt_version="v1")
    baseline = always_hold(original)
    checkpoints.append(baseline)
    checkpoints.append(replace(baseline, model_name="model", round_id="round_1"))
    with pytest.raises(PredictionError, match="Checkpoint decision_date"):
        RunQuantitativeBaselines(packets, BASELINES, checkpoints).run()
    with pytest.raises(PredictionError, match="Checkpoint decision_date"):
        RunIsolatedAgentPredictor(packets, predictor, checkpoints, evaluations).run("round_1")
    predictor.predict.assert_not_called()
    assert len(checkpoints.load()) == 2
    output = EvaluateAndAnalyzeErrors(packets, checkpoints, evaluations).run()
    assert output["models"] == output["timeline"][0]["predictions"] == []


def test_legacy_checkpoint_loads_but_cannot_resume(tmp_path: Path, packet: FomcMeetingPacket) -> None:
    packets, checkpoints, evaluations = _repositories(tmp_path)
    packets.save([packet])
    record = always_hold(packet).to_dict()
    del record["decision_date"], record["prompt_version"]
    checkpoints.path.parent.mkdir()
    checkpoints.path.write_text(json.dumps(record) + "\n")
    cached, = checkpoints.load()
    assert cached.decision_date is None
    assert cached.prompt_version == "v1"
    with pytest.raises(PredictionError, match="Checkpoint decision_date"):
        RunQuantitativeBaselines(packets, BASELINES, checkpoints).run()


def test_resume_rejects_prompt_version_change(tmp_path: Path, meeting_packets: list[FomcMeetingPacket]) -> None:
    packets, checkpoints, evaluations = _repositories(tmp_path)
    packets.save(meeting_packets[1:])
    past = replace(always_hold(meeting_packets[0]), model_name="model", round_id="round_1")
    checkpoints.append(past)
    predictor = Mock(model_name="model", prompt_version="v2")
    runner = RunIsolatedAgentPredictor(packets, predictor, checkpoints, evaluations)
    with pytest.raises(PredictionError, match="prompt_version v1"):
        runner.run("round_1", max_meetings=0)
    predictor.predict.assert_not_called()
    assert checkpoints.load() == [past]
    assert evaluations.load_run_state() == {}


def test_checkpoint_retains_valid_jsonl_on_failed_write(tmp_path: Path, packet: FomcMeetingPacket) -> None:
    _, checkpoints, _ = _repositories(tmp_path)
    valid = replace(always_hold(packet), reasoning="Line A\u2028Line B")
    checkpoints.append(valid)
    invalid = replace(valid, round_id="another_round", confidence=float("nan"))
    with pytest.raises(ValueError):
        checkpoints.append(invalid)
    assert checkpoints.load() == [valid]


def test_evaluate_all_models_and_rounds(tmp_path: Path, meeting_packets: list[FomcMeetingPacket]) -> None:
    packets, checkpoints, evaluations = _repositories(tmp_path)
    packets.save(meeting_packets)
    baseline_results = RunQuantitativeBaselines(packets, BASELINES, checkpoints).run()
    assert len(baseline_results) == 9
    for round_id in ("round_1", "round_2"):
        checkpoints.append(PredictionResult(
            "M-002", "model", round_id, RateDirection.CUT, -25, 0.9,
            decision_date=meeting_packets[1].decision_date,
        ))

    output = EvaluateAndAnalyzeErrors(packets, checkpoints, evaluations).run()
    assert output == evaluations.load_evaluation()
    assert len(output["models"]) == 5
    assert len(output["timeline"]) == 3
    assert len(output["timeline"][1]["predictions"]) == 5
    model_round = next(model for model in output["models"] if model["round_id"] == "round_2")
    assert model_round["direction_accuracy"] == 1
    assert model_round["exact_bps_accuracy"] == 0
    assert output["shared_meeting_ids"] == ["M-002"]
    assert len(output["shared_comparison"]) == 5
    assert {model["total_meetings"] for model in output["shared_comparison"]} == {1}
    full_hold = next(model for model in output["models"] if model["model_name"] == "always_hold")
    shared_hold = next(model for model in output["shared_comparison"] if model["model_name"] == "always_hold")
    assert (full_hold["total_meetings"], full_hold["direction_accuracy"]) == (3, pytest.approx(1 / 3))
    assert shared_hold["direction_accuracy"] == 0
    models = evaluations.load_error_analysis()["models"]
    hold = next(model["slices"] for model in models if model["model_name"] == "always_hold")
    assert hold["turning_points"]["direction_error_count"] == 1
    assert hold["cut_errors"]["direction_error_count"] == 2
    assert hold["hold_errors"]["total_meetings"] == 1
    assert hold["hike_errors"]["total_meetings"] == 0


def test_disjoint_runs_have_no_shared_metrics(tmp_path: Path, meeting_packets: list[FomcMeetingPacket]) -> None:
    packets, checkpoints, evaluations = _repositories(tmp_path)
    packets.save(meeting_packets)
    checkpoints.append(always_hold(meeting_packets[0], "round_1"))
    checkpoints.append(always_hold(meeting_packets[1], "round_2"))
    output = EvaluateAndAnalyzeErrors(packets, checkpoints, evaluations).run()
    assert len(output["models"]) == 2
    assert output["shared_meeting_ids"] == output["shared_comparison"] == []


def test_cli_runs_baselines_and_evaluation(tmp_path: Path, meeting_packets: list[FomcMeetingPacket]) -> None:
    packets, checkpoints, evaluations = _repositories(tmp_path)
    packets.save(meeting_packets)
    assert main(["--root", str(tmp_path), "run-baselines"]) == 0
    assert main(["--root", str(tmp_path), "evaluate"]) == 0
    assert len(checkpoints.load()) == 9
    assert evaluations.load_evaluation()["total_meetings"] == 3
