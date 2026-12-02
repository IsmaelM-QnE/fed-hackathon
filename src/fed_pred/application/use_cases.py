from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Sequence
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import date, timedelta
from operator import attrgetter
from threading import Lock

from fed_pred.domain.banks import FED, BankProfile
from fed_pred.domain.exceptions import DataFetchError, LeakageViolationError, PredictionError
from fed_pred.domain.leakage_guard import assert_no_future_dates, validate_packet_no_leakage
from fed_pred.domain.metrics import compute_evaluation_metrics
from fed_pred.domain.models import (
    FomcMeetingPacket, JsonRecord, MacroVintagePoint, MarketObservation, PredictionResult,
    RateDecision, RateDirection,
)

from .ports import (
    EvaluationRepository, FedCalendarRepository, MacroVintageRepository, MarketSeriesRepository,
    PacketRepository, PredictionCheckpointStore, RatePredictor, VersionedRatePredictor,
)

_DAY = timedelta(days=1)


def _rate_decision(
    decision_date: date, next_date: date | None, targets: dict[date, tuple[float, float]],
    target_dates: list[date],
) -> tuple[RateDecision, date, date]:
    cutoff = decision_date - _DAY
    pre_index = bisect_right(target_dates, cutoff) - 1
    preferred_date = decision_date + _DAY
    post_limit = preferred_date + _DAY
    if next_date is not None:
        post_limit = min(post_limit, next_date - _DAY)

    if preferred_date <= post_limit and preferred_date in targets:
        post_date = preferred_date
    else:
        post_index = bisect_right(target_dates, post_limit) - 1
        if post_index < 0 or target_dates[post_index] < decision_date:
            raise DataFetchError(f"No post-decision FRED target range for {decision_date}")
        post_date = target_dates[post_index]
    if pre_index < 0:
        raise DataFetchError(f"No pre-decision FRED target range for {decision_date}")

    pre_date = target_dates[pre_index]
    prev_upper, prev_lower = targets[pre_date]
    upper, lower = targets[post_date]
    if prev_lower > prev_upper or lower > upper:
        raise DataFetchError(f"Invalid FRED target range for {decision_date}")

    delta = round(((upper + lower) - (prev_upper + prev_lower)) * 50)
    return (
        RateDecision(
            decision_date, upper, lower, prev_upper, prev_lower, delta, RateDirection.from_delta(delta),
        ),
        pre_date,
        post_date,
    )


def _lagged_rate_decision(
    decision_date: date, next_date: date | None, targets: dict[date, tuple[float, float]],
    target_dates: list[date], window_days: int,
) -> tuple[RateDecision, date, date]:
    """Label a decision whose rate takes effect days later, without reaching the next meeting."""
    post_limit = decision_date + window_days * _DAY
    if next_date is not None:
        post_limit = min(post_limit, next_date - _DAY)
    pre_index = bisect_right(target_dates, decision_date - _DAY) - 1
    post_index = bisect_right(target_dates, post_limit) - 1
    if pre_index < 0:
        raise DataFetchError(f"No pre-decision policy rate for {decision_date}")
    if post_index < 0 or target_dates[post_index] < decision_date:
        raise DataFetchError(f"No post-decision policy rate for {decision_date}")
    pre_date, post_date = target_dates[pre_index], target_dates[post_index]
    prev_upper, prev_lower = targets[pre_date]
    upper, lower = targets[post_date]
    delta = round(((upper + lower) - (prev_upper + prev_lower)) * 50)
    return (
        RateDecision(
            decision_date, upper, lower, prev_upper, prev_lower, delta, RateDirection.from_delta(delta),
        ),
        pre_date,
        post_date,
    )


class BuildPointInTimeDataset:
    def __init__(
        self, calendar: FedCalendarRepository, macro: MacroVintageRepository,
        market: MarketSeriesRepository, packets: PacketRepository, profile: BankProfile = FED,
    ) -> None:
        self.calendar = calendar
        self.vintages = macro
        self.targets = market
        self.packets = packets
        self.profile = profile
        self._latest_obs: dict[str, str] = {}

    def _vintage(self, series_id: str, cutoff: date) -> Sequence[MacroVintagePoint]:
        points = self.vintages.fetch_vintage(series_id, cutoff)
        assert_no_future_dates(cutoff, (point.obs_date for point in points),
                               (point.vintage_date for point in points))
        if any(point.vintage_date != cutoff for point in points):
            raise LeakageViolationError(f"{series_id} must use the exact cutoff vintage")
        if (not points and series_id in self.profile.required_series) or any(
            point.series_id != series_id for point in points
        ):
            raise DataFetchError(f"Invalid {series_id} observations for vintage {cutoff}")
        return self._fresh(series_id, cutoff, points)

    def _fresh(
        self, series_id: str, cutoff: date, points: Sequence[MacroVintagePoint],
    ) -> Sequence[MacroVintagePoint]:
        """Drop a series whose vintage stopped updating, so stale levels never pose as current."""
        max_age = self.profile.max_obs_age_days.get(series_id)
        if max_age is None:
            return points
        if not points:
            self._latest_obs[series_id] = "unavailable"
            return points
        latest = max(point.obs_date for point in points)
        if (cutoff - latest).days > max_age:
            self._latest_obs[series_id] = f"{latest.isoformat()} (stale, excluded)"
            return ()
        self._latest_obs[series_id] = latest.isoformat()
        return points

    def _market_snapshot(self, cutoff: date) -> dict[str, MarketObservation]:
        latest = {}
        for series_id in self.profile.market_series:
            points = self._vintage(series_id, cutoff)
            if points:
                point = max(points, key=attrgetter("obs_date"))
                latest[series_id] = MarketObservation(series_id, point.obs_date, point.value, point.vintage_date)
        return latest

    def run(self) -> list[FomcMeetingPacket]:
        statements = sorted(self.calendar.list_statements(), key=attrgetter("meeting_date"))
        dates = [statement.meeting_date for statement in statements]
        if len(set(dates)) != len(dates):
            raise DataFetchError("The policy calendar contains duplicate statement dates")
        if not any(2015 <= day.year <= 2025 for day in dates):
            raise DataFetchError("The policy calendar contains no statements for the dataset period")

        target_levels = {}
        for series_id in self.profile.target_series:
            history = self.targets.fetch_daily(series_id)
            if any(point.series_id != series_id for point in history):
                raise DataFetchError(f"Invalid observations for {series_id}")
            target_levels[series_id] = {point.obs_date: point.value for point in history}
        # A single policy rate is stored as a zero-width range.
        uppers = target_levels[self.profile.target_series[0]]
        lowers = target_levels[self.profile.target_series[-1]]
        targets = {day: (uppers[day], lowers[day]) for day in uppers.keys() & lowers.keys()}
        target_dates = sorted(targets)

        packets = []
        for index, decision_date in enumerate(dates):
            if not 2015 <= decision_date.year <= 2025:
                continue
            cutoff = decision_date - _DAY
            next_date = dates[index + 1] if index + 1 < len(dates) else None
            window = self.profile.label_window_days
            if window is None:
                decision, pre_date, post_date = _rate_decision(decision_date, next_date, targets, target_dates)
            else:
                decision, pre_date, post_date = _lagged_rate_decision(
                    decision_date, next_date, targets, target_dates, window,
                )
            self._latest_obs = {}

            # Eighteen calendar-month lags cover YoY inflation momentum six months back.
            macro = {
                series_id: sorted(self._vintage(series_id, cutoff), key=attrgetter("obs_date"))[-19:]
                for series_id in self.profile.macro_series
            }
            latest = self._market_snapshot(cutoff)
            features = self.profile.derive(macro, latest, (decision.prev_upper + decision.prev_lower) / 2)
            packet = FomcMeetingPacket(
                meeting_id=f"M-{len(packets) + 1:03d}",
                decision_date=decision_date,
                cutoff_date=cutoff,
                ground_truth=decision,
                prev_statement=statements[index - 1] if index else None,
                macro_vintages=tuple(point for history in macro.values() for point in history),
                market_series=tuple(latest.values()),
                derived_features=features,
                audit={
                    "macro_vintage_date": cutoff.isoformat(),
                    "pre_target_obs_date": pre_date.isoformat(),
                    "post_target_obs_date": post_date.isoformat(),
                    **self.profile.audit_notes(macro),
                    **{f"latest_obs_{series_id}": status for series_id, status in self._latest_obs.items()},
                },
            )
            validate_packet_no_leakage(packet)
            packets.append(packet)
        self.packets.save(packets)
        return packets


def _checked_prediction(
    predictor: RatePredictor, packet: FomcMeetingPacket, round_id: str,
) -> PredictionResult:
    validate_packet_no_leakage(packet)
    prediction = predictor.predict(packet, round_id)
    if prediction.key != (round_id, predictor.model_name, packet.meeting_id):
        raise PredictionError("Predictor returned a result for a different meeting, model, or round")
    if prediction.decision_date != packet.decision_date:
        raise PredictionError(f"Predictor returned a different decision_date for {packet.meeting_id}")
    return prediction


def _check_checkpoint_date(prediction: PredictionResult, decision_date: date) -> None:
    if prediction.decision_date != decision_date:
        raise PredictionError(
            f"Checkpoint decision_date for {prediction.round_id}/{prediction.model_name}/{prediction.meeting_id} "
            f"is {prediction.decision_date}, expected {decision_date}. Use a fresh round or archive the conflicting cache."
        )


class RunQuantitativeBaselines:
    def __init__(
        self, packets: PacketRepository, predictors: Sequence[RatePredictor], checkpoints: PredictionCheckpointStore,
    ) -> None:
        self.packets = packets
        self.predictors = predictors
        self.checkpoints = checkpoints

    def run(self, round_id: str = "baseline") -> list[PredictionResult]:
        packets = self.packets.load()
        dates = {packet.meeting_id: packet.decision_date for packet in packets}
        models = {predictor.model_name for predictor in self.predictors}
        cached = {}
        for prediction in self.checkpoints.load():
            if prediction.round_id == round_id and prediction.model_name in models and prediction.meeting_id in dates:
                _check_checkpoint_date(prediction, dates[prediction.meeting_id])
                cached[prediction.key] = prediction
        results = []
        for packet in packets:
            for predictor in self.predictors:
                key = (round_id, predictor.model_name, packet.meeting_id)
                if key not in cached:
                    prediction = _checked_prediction(predictor, packet, round_id)
                    self.checkpoints.append(prediction)
                    cached[key] = prediction
                results.append(cached[key])
        return results


class RunIsolatedAgentPredictor:
    def __init__(
        self, packets: PacketRepository, predictor: VersionedRatePredictor, checkpoints: PredictionCheckpointStore,
        evaluations: EvaluationRepository,
    ) -> None:
        self.packets = packets
        self.predictor = predictor
        self.checkpoints = checkpoints
        self.evaluations = evaluations

    def _save_state(
        self, round_id: str, status: str, total: int, completed: dict[str, PredictionResult],
        last_meeting_id: str | None,
    ) -> None:
        self.evaluations.save_run_state({
            "phase": "run-predictor",
            "status": status,
            "model_name": self.predictor.model_name,
            "round_id": round_id,
            "completed_meetings": len(completed),
            "total_meetings": total,
            "last_meeting_id": last_meeting_id,
            "input_tokens": sum(result.input_tokens for result in completed.values()),
            "cached_input_tokens": sum(result.cached_input_tokens for result in completed.values()),
            "output_tokens": sum(result.output_tokens for result in completed.values()),
        })

    def run(
        self, round_id: str, max_meetings: int | None = None, concurrency: int = 1,
    ) -> list[PredictionResult]:
        """Apply the limit to new work and resume from committed predictions after interruption."""
        if max_meetings is not None and max_meetings < 0:
            raise ValueError("max_meetings must be nonnegative")
        if concurrency < 1 or concurrency > 2:
            raise ValueError("concurrency must be 1 or 2")
        packets = self.packets.load()
        dates = {packet.meeting_id: packet.decision_date for packet in packets}
        completed: dict[str, PredictionResult] = {}
        version = self.predictor.prompt_version
        for prediction in self.checkpoints.load():
            if prediction.key[:2] != (round_id, self.predictor.model_name):
                continue
            if prediction.prompt_version != version:
                raise PredictionError(
                    f"Round {round_id} for {self.predictor.model_name} uses prompt_version "
                    f"{prediction.prompt_version}. Use a fresh round for {version}."
                )
            if prediction.meeting_id in dates:
                _check_checkpoint_date(prediction, dates[prediction.meeting_id])
                completed[prediction.meeting_id] = prediction
        total = len(packets)
        last_meeting_id = next(reversed(completed), None)
        self._save_state(round_id, "running", total, completed, last_meeting_id)
        pending = [packet for packet in packets if packet.meeting_id not in completed]
        if max_meetings is not None:
            pending = pending[:max_meetings]

        if concurrency == 1:
            for packet in pending:
                try:
                    prediction = _checked_prediction(self.predictor, packet, round_id)
                    if prediction.prompt_version != version:
                        raise PredictionError(
                            f"Predictor returned a different prompt_version for {packet.meeting_id}"
                        )
                except PredictionError:
                    self._save_state(round_id, "failed", total, completed, last_meeting_id)
                    raise
                self.checkpoints.append(prediction)
                completed[packet.meeting_id] = prediction
                last_meeting_id = packet.meeting_id
                self._save_state(round_id, "running", total, completed, last_meeting_id)
        else:
            lock = Lock()
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                futures = {
                    pool.submit(_checked_prediction, self.predictor, packet, round_id): packet
                    for packet in pending
                }
                while futures:
                    done, _ = wait(futures, return_when=FIRST_COMPLETED)
                    for future in done:
                        packet = futures.pop(future)
                        try:
                            prediction = future.result()
                            if prediction.prompt_version != version:
                                raise PredictionError(
                                    f"Predictor returned a different prompt_version for {packet.meeting_id}"
                                )
                        except PredictionError:
                            for rem in futures:
                                rem.cancel()
                            with lock:
                                self._save_state(round_id, "failed", total, completed, last_meeting_id)
                            raise
                        self.checkpoints.append(prediction)
                        with lock:
                            completed[packet.meeting_id] = prediction
                            last_meeting_id = packet.meeting_id
                            self._save_state(round_id, "running", total, completed, last_meeting_id)
        status = "completed" if len(completed) == total else "paused"
        self._save_state(round_id, status, total, completed, last_meeting_id)
        return [completed[packet.meeting_id] for packet in packets if packet.meeting_id in completed]


def _turning_points(packets: Sequence[FomcMeetingPacket]) -> set[str]:
    """Mark the first hike or cut after a hold or a move in the other direction."""
    result = set()
    previous = RateDirection.HOLD
    for packet in packets:
        direction = packet.ground_truth.direction
        if direction != RateDirection.HOLD and previous != direction:
            result.add(packet.meeting_id)
        previous = direction
    return result


def _error_slice(pairs: Sequence[tuple[FomcMeetingPacket, PredictionResult]]) -> JsonRecord:
    return {
        "total_meetings": len(pairs),
        "direction_error_count": sum(packet.ground_truth.direction != guess.direction for packet, guess in pairs),
        "exact_bps_error_count": sum(packet.ground_truth.delta_bps != guess.delta_bps for packet, guess in pairs),
        "errors": [
            {
                "meeting_id": packet.meeting_id,
                "actual_direction": packet.ground_truth.direction.value,
                "predicted_direction": guess.direction.value,
                "actual_delta_bps": packet.ground_truth.delta_bps,
                "predicted_delta_bps": guess.delta_bps,
            }
            for packet, guess in pairs
            if packet.ground_truth.direction != guess.direction or packet.ground_truth.delta_bps != guess.delta_bps
        ],
    }


def _evaluation_metrics(
    pairs: Sequence[tuple[FomcMeetingPacket, PredictionResult]], model_name: str, round_id: str,
) -> JsonRecord:
    return compute_evaluation_metrics(
        [packet.ground_truth for packet, _ in pairs],
        [guess for _, guess in pairs],
        model_name,
        round_id,
    ).to_dict()


class EvaluateAndAnalyzeErrors:
    def __init__(
        self, packets: PacketRepository, checkpoints: PredictionCheckpointStore, evaluations: EvaluationRepository,
    ) -> None:
        self.packets = packets
        self.checkpoints = checkpoints
        self.evaluations = evaluations

    def run(self) -> JsonRecord:
        packets = sorted(self.packets.load(), key=attrgetter("decision_date"))
        meeting_keys = {(packet.meeting_id, packet.decision_date) for packet in packets}
        by_round: dict[tuple[str, str], dict[str, PredictionResult]] = defaultdict(dict)
        for prediction in self.checkpoints.load():
            if (prediction.meeting_id, prediction.decision_date) in meeting_keys:
                by_round[prediction.key[:2]][prediction.meeting_id] = prediction

        model_rounds = sorted(by_round.items())
        shared_ids = set.intersection(*(set(predictions) for _, predictions in model_rounds)) if model_rounds else set()
        turning_points = _turning_points(packets)
        metrics = []
        shared_comparison = []
        analysis = []
        for (round_id, model_name), predictions in model_rounds:
            pairs = [(packet, predictions[packet.meeting_id]) for packet in packets if packet.meeting_id in predictions]
            metrics.append(_evaluation_metrics(pairs, model_name, round_id))
            if shared_ids:
                shared_pairs = [pair for pair in pairs if pair[0].meeting_id in shared_ids]
                shared_comparison.append(_evaluation_metrics(shared_pairs, model_name, round_id))
            analysis.append({
                "round_id": round_id,
                "model_name": model_name,
                "slices": {
                    "turning_points": _error_slice([pair for pair in pairs if pair[0].meeting_id in turning_points]),
                    **{
                        f"{direction.value}_errors": _error_slice(
                            [pair for pair in pairs if pair[0].ground_truth.direction == direction],
                        )
                        for direction in RateDirection
                    },
                },
            })

        evaluation = {
            "total_meetings": len(packets),
            "models": metrics,
            "shared_meeting_ids": [packet.meeting_id for packet in packets if packet.meeting_id in shared_ids],
            "shared_comparison": shared_comparison,
            "timeline": [
                {
                    "meeting_id": packet.meeting_id,
                    "decision_date": packet.decision_date.isoformat(),
                    "actual_direction": packet.ground_truth.direction.value,
                    "actual_delta_bps": packet.ground_truth.delta_bps,
                    "actual_target_midpoint": packet.ground_truth.target_midpoint,
                    "predictions": [
                        predictions[packet.meeting_id].to_dict()
                        for _, predictions in model_rounds if packet.meeting_id in predictions
                    ],
                }
                for packet in packets
            ],
        }
        self.evaluations.save_evaluation(evaluation)
        self.evaluations.save_error_analysis({"models": analysis})
        return evaluation
