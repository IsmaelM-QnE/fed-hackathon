from __future__ import annotations

from collections.abc import Iterator, Sequence
from math import isfinite, log

from .models import EvaluationMetrics, PredictionResult, RateDecision, RateDirection

_CLASSES = tuple(direction.value for direction in RateDirection)


def _average(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _pairs(
    actual: Sequence[RateDecision], predicted: Sequence[PredictionResult],
) -> Iterator[tuple[RateDecision, PredictionResult]]:
    return zip(actual, predicted, strict=True)


def direction_accuracy(actual: Sequence[RateDecision], predicted: Sequence[PredictionResult]) -> float:
    return _average([truth.direction == guess.direction for truth, guess in _pairs(actual, predicted)])


def exact_bps_accuracy(actual: Sequence[RateDecision], predicted: Sequence[PredictionResult]) -> float:
    return _average([truth.delta_bps == guess.delta_bps for truth, guess in _pairs(actual, predicted)])


def confusion_matrix(
    actual: Sequence[RateDecision], predicted: Sequence[PredictionResult],
) -> dict[str, dict[str, int]]:
    matrix = {truth: dict.fromkeys(_CLASSES, 0) for truth in _CLASSES}
    for truth, guess in _pairs(actual, predicted):
        matrix[truth.direction.value][guess.direction.value] += 1
    return matrix


def _class_metrics(matrix: dict[str, dict[str, int]]) -> dict[str, dict[str, float | int]]:
    result: dict[str, dict[str, float | int]] = {}
    for label in _CLASSES:
        true_positives = matrix[label][label]
        support = sum(matrix[label].values())
        predictions = sum(row[label] for row in matrix.values())
        result[label] = {
            "support": support,
            "precision": true_positives / predictions if predictions else 0.0,
            "recall": true_positives / support if support else 0.0,
            "f1": 2 * true_positives / (support + predictions) if support + predictions else 0.0,
        }
    return result


def macro_f1(actual: Sequence[RateDecision], predicted: Sequence[PredictionResult]) -> float:
    return _average([row["f1"] for row in _class_metrics(confusion_matrix(actual, predicted)).values()])


def class_probabilities(prediction: PredictionResult) -> dict[str, float]:
    """Treat confidence as the predicted class probability and split the remainder evenly."""
    confidence = prediction.confidence
    if not isfinite(confidence) or not 0 <= confidence <= 1:
        raise ValueError("Prediction confidence must be finite and between 0 and 1")
    return {
        label: confidence if label == prediction.direction.value else (1 - confidence) / 2
        for label in _CLASSES
    }


def brier_score(actual: Sequence[RateDecision], predicted: Sequence[PredictionResult]) -> float:
    return _average([
        sum((probability - (label == truth.direction.value)) ** 2 for label, probability in
            class_probabilities(guess).items())
        for truth, guess in _pairs(actual, predicted)
    ])


def log_loss(actual: Sequence[RateDecision], predicted: Sequence[PredictionResult]) -> float:
    return _average([
        -log(max(1e-15, class_probabilities(guess)[truth.direction.value]))
        for truth, guess in _pairs(actual, predicted)
    ])


def compute_evaluation_metrics(
    actual: Sequence[RateDecision], predicted: Sequence[PredictionResult],
    model_name: str, round_id: str,
) -> EvaluationMetrics:
    matrix = confusion_matrix(actual, predicted)
    per_class = _class_metrics(matrix)
    return EvaluationMetrics(
        model_name=model_name, round_id=round_id, total_meetings=len(actual),
        direction_accuracy=direction_accuracy(actual, predicted),
        exact_bps_accuracy=exact_bps_accuracy(actual, predicted),
        macro_f1=_average([row["f1"] for row in per_class.values()]),
        brier_score=brier_score(actual, predicted), log_loss=log_loss(actual, predicted),
        confusion_matrix=matrix, per_class=per_class,
    )
