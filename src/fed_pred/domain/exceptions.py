from __future__ import annotations


class FedPredError(Exception):
    """Base error for pipeline failures."""


class LeakageViolationError(FedPredError):
    """A model input violates a point-in-time or anonymization boundary."""


class DataFetchError(FedPredError):
    """The source did not provide usable data for the requested period."""


class PredictionError(FedPredError):
    """A predictor failed or returned an invalid result."""
