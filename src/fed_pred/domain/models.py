from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping

JsonRecord = dict[str, Any]


class RateDirection(str, Enum):
    CUT = "cut"
    HOLD = "hold"
    HIKE = "hike"

    @classmethod
    def from_delta(cls, delta_bps: int) -> RateDirection:
        if delta_bps < 0:
            return cls.CUT
        if delta_bps > 0:
            return cls.HIKE
        return cls.HOLD


@dataclass(frozen=True)
class MacroVintagePoint:
    series_id: str
    obs_date: date
    vintage_date: date
    value: float

    def to_dict(self) -> JsonRecord:
        return {
            **asdict(self),
            "obs_date": self.obs_date.isoformat(),
            "vintage_date": self.vintage_date.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: JsonRecord) -> MacroVintagePoint:
        return cls(
            data["series_id"], date.fromisoformat(data["obs_date"]),
            date.fromisoformat(data["vintage_date"]), data["value"],
        )


@dataclass(frozen=True)
class MarketObservation:
    series_id: str
    obs_date: date
    value: float
    vintage_date: date | None = None

    def to_dict(self) -> JsonRecord:
        return {
            **asdict(self),
            "obs_date": self.obs_date.isoformat(),
            "vintage_date": self.vintage_date.isoformat() if self.vintage_date else None,
        }

    @classmethod
    def from_dict(cls, data: JsonRecord) -> MarketObservation:
        vintage = data.get("vintage_date")
        return cls(data["series_id"], date.fromisoformat(data["obs_date"]), data["value"],
                   date.fromisoformat(vintage) if vintage is not None else None)


@dataclass(frozen=True)
class RateDecision:
    decision_date: date
    target_upper: float
    target_lower: float
    prev_upper: float
    prev_lower: float
    delta_bps: int
    direction: RateDirection

    @property
    def target_midpoint(self) -> float:
        return (self.target_upper + self.target_lower) / 2

    def to_dict(self) -> JsonRecord:
        return {
            **asdict(self),
            "decision_date": self.decision_date.isoformat(),
            "direction": self.direction.value,
        }

    @classmethod
    def from_dict(cls, data: JsonRecord) -> RateDecision:
        return cls(**{
            **data,
            "decision_date": date.fromisoformat(data["decision_date"]),
            "direction": RateDirection(data["direction"]),
        })


@dataclass(frozen=True)
class StatementRef:
    meeting_date: date
    url: str
    text: str

    def to_dict(self) -> JsonRecord:
        return {**asdict(self), "meeting_date": self.meeting_date.isoformat()}

    @classmethod
    def from_dict(cls, data: JsonRecord) -> StatementRef:
        return cls(date.fromisoformat(data["meeting_date"]), data["url"], data["text"])


@dataclass(frozen=True)
class FomcMeetingPacket:
    meeting_id: str
    decision_date: date
    cutoff_date: date
    ground_truth: RateDecision
    prev_statement: StatementRef | None
    macro_vintages: tuple[MacroVintagePoint, ...]
    market_series: tuple[MarketObservation, ...]
    derived_features: Mapping[str, float | None]
    audit: Mapping[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "macro_vintages", tuple(self.macro_vintages))
        object.__setattr__(self, "market_series", tuple(self.market_series))
        object.__setattr__(self, "derived_features", MappingProxyType(dict(self.derived_features)))
        object.__setattr__(self, "audit", MappingProxyType(dict(self.audit)))

    def to_dict(self) -> JsonRecord:
        return {
            "meeting_id": self.meeting_id,
            "decision_date": self.decision_date.isoformat(),
            "cutoff_date": self.cutoff_date.isoformat(),
            "ground_truth": self.ground_truth.to_dict(),
            "prev_statement": self.prev_statement.to_dict() if self.prev_statement else None,
            "macro_vintages": [point.to_dict() for point in self.macro_vintages],
            "market_series": [point.to_dict() for point in self.market_series],
            "derived_features": dict(self.derived_features),
            "audit": dict(self.audit),
        }

    @classmethod
    def from_dict(cls, data: JsonRecord) -> FomcMeetingPacket:
        statement = data["prev_statement"]
        return cls(
            data["meeting_id"], date.fromisoformat(data["decision_date"]),
            date.fromisoformat(data["cutoff_date"]), RateDecision.from_dict(data["ground_truth"]),
            StatementRef.from_dict(statement) if statement is not None else None,
            tuple(MacroVintagePoint.from_dict(point) for point in data["macro_vintages"]),
            tuple(MarketObservation.from_dict(point) for point in data["market_series"]),
            data["derived_features"], data["audit"],
        )


@dataclass(frozen=True)
class PredictionResult:
    meeting_id: str
    model_name: str
    round_id: str
    direction: RateDirection
    delta_bps: int
    confidence: float
    key_drivers: tuple[str, ...] = ()
    reasoning: str = ""
    prompt_hash: str = ""
    latency_ms: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    decision_date: date | None = None
    prompt_version: str = "v1"

    def __post_init__(self) -> None:
        object.__setattr__(self, "key_drivers", tuple(self.key_drivers))

    @property
    def key(self) -> tuple[str, str, str]:
        return self.round_id, self.model_name, self.meeting_id

    def to_dict(self) -> JsonRecord:
        return {
            **asdict(self),
            "direction": self.direction.value,
            "key_drivers": list(self.key_drivers),
            "decision_date": self.decision_date.isoformat() if self.decision_date else None,
        }

    @classmethod
    def from_dict(cls, data: JsonRecord) -> PredictionResult:
        day = data.get("decision_date")
        return cls(**{
            **data,
            "direction": RateDirection(data["direction"]),
            "decision_date": date.fromisoformat(day) if day is not None else None,
        })


@dataclass(frozen=True)
class EvaluationMetrics:
    model_name: str
    round_id: str
    total_meetings: int
    direction_accuracy: float
    exact_bps_accuracy: float
    macro_f1: float
    brier_score: float
    log_loss: float
    confusion_matrix: dict[str, dict[str, int]]
    per_class: dict[str, dict[str, float | int]]

    def to_dict(self) -> JsonRecord:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: JsonRecord) -> EvaluationMetrics:
        return cls(**data)
