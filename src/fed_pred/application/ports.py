from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Protocol

from fed_pred.domain.models import (
    FomcMeetingPacket, JsonRecord, MacroVintagePoint, MarketObservation,
    PredictionResult, StatementRef,
)


class FedCalendarRepository(Protocol):
    def list_statements(self) -> Sequence[StatementRef]:
        """Include the preceding statement for the first meeting in the dataset."""
        ...


class MacroVintageRepository(Protocol):
    def fetch_vintage(self, series_id: str, vintage_date: date) -> Sequence[MacroVintagePoint]:
        """Return as-of observations for macro or market series."""
        ...


class MarketSeriesRepository(Protocol):
    def fetch_daily(self, series_id: str) -> Sequence[MarketObservation]:
        """Return the daily target range history used to label decisions."""
        ...


class PacketRepository(Protocol):
    def save(self, packets: Sequence[FomcMeetingPacket]) -> None: ...

    def load(self) -> Sequence[FomcMeetingPacket]: ...


class RatePredictor(Protocol):
    @property
    def model_name(self) -> str: ...

    def predict(self, packet: FomcMeetingPacket, round_id: str) -> PredictionResult: ...


class VersionedRatePredictor(RatePredictor, Protocol):
    @property
    def prompt_version(self) -> str: ...


class PredictionCheckpointStore(Protocol):
    def load(self) -> Sequence[PredictionResult]: ...

    def append(self, prediction: PredictionResult) -> None: ...


class EvaluationRepository(Protocol):
    def save_evaluation(self, evaluation: JsonRecord) -> None: ...

    def load_evaluation(self) -> JsonRecord: ...

    def save_error_analysis(self, analysis: JsonRecord) -> None: ...

    def load_error_analysis(self) -> JsonRecord: ...

    def save_run_state(self, state: JsonRecord) -> None: ...

    def load_run_state(self) -> JsonRecord: ...
