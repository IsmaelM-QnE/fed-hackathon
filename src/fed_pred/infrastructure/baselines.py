from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from fed_pred.domain.models import FomcMeetingPacket, PredictionResult, RateDirection

_STEP_BPS = 25


def _rate_step(gap_pp: float) -> int:
    gap_bps = round(gap_pp * 100, 8)
    if gap_bps >= _STEP_BPS:
        return _STEP_BPS
    if gap_bps <= -_STEP_BPS:
        return -_STEP_BPS
    return 0


def _result(
    packet: FomcMeetingPacket, round_id: str, name: str, delta: int, driver: str, confidence: float = 0.6,
) -> PredictionResult:
    return PredictionResult(
        packet.meeting_id, name, round_id, RateDirection.from_delta(delta), delta, confidence,
        key_drivers=(driver,), reasoning=driver, decision_date=packet.decision_date,
    )


def always_hold(packet: FomcMeetingPacket, round_id: str = "baseline") -> PredictionResult:
    return _result(packet, round_id, "always_hold", 0, "Assume the Committee keeps the current target.")


def spread_2y_effr(packet: FomcMeetingPacket, round_id: str = "baseline") -> PredictionResult:
    two_year = packet.derived_features.get("dgs2")
    effr = packet.derived_features.get("effr_level")
    if two_year is None or effr is None:
        return _result(packet, round_id, "spread_2y_effr", 0, "Two-year yield or effective rate is unavailable.", 1 / 3)
    gap = two_year - effr
    return _result(
        packet, round_id, "spread_2y_effr", _rate_step(gap),
        f"The two-year yield minus the effective rate is {gap:+.2f} percentage points.",
    )


def taylor_rule(packet: FomcMeetingPacket, round_id: str = "baseline") -> PredictionResult:
    inflation = packet.derived_features.get("core_pce_yoy")
    unemployment = packet.derived_features.get("unrate_level")
    target = packet.derived_features.get("target_mid")
    if inflation is None or unemployment is None or target is None:
        return _result(packet, round_id, "taylor_rule", 0, "Core PCE, unemployment or target rate is unavailable.", 1 / 3)

    # Approximate the output gap with Okun's law using 4% neutral unemployment.
    output_gap = -2 * (unemployment - 4)
    implied_rate = 2 + inflation + 0.5 * (inflation - 2) + 0.5 * output_gap
    return _result(
        packet, round_id, "taylor_rule", _rate_step(implied_rate - target),
        f"The Taylor rule implies a {implied_rate:.2f}% rate against a {target:.2f}% target midpoint.",
    )


@dataclass(frozen=True)
class BaselinePredictor:
    model_name: str
    rule: Callable[[FomcMeetingPacket, str], PredictionResult]

    def predict(self, packet: FomcMeetingPacket, round_id: str) -> PredictionResult:
        return self.rule(packet, round_id)


def spread_3m_dfr(packet: FomcMeetingPacket, round_id: str = "baseline") -> PredictionResult:
    gap = packet.derived_features.get("spread_3m_target_mid")
    if gap is None:
        return _result(packet, round_id, "spread_3m_dfr", 0, "Three-month interbank rate is unavailable.", 1 / 3)
    return _result(
        packet, round_id, "spread_3m_dfr", _rate_step(gap),
        f"The three-month interbank rate minus the deposit facility rate is {gap:+.2f} percentage points.",
    )


_EURO_NEUTRAL_REAL_RATE = 0.0
_EURO_INFLATION_TARGET = 2.0


def ecb_taylor_rule(packet: FomcMeetingPacket, round_id: str = "baseline") -> PredictionResult:
    """Inflation-only Taylor rule for the deposit facility rate.

    Uses a 0% neutral real rate (euro-area estimates sat near zero over the sample) and the
    ECB's 2% target. The output-gap term is omitted because point-in-time unemployment
    vintages are missing for most meetings; core inflation is preferred when available.
    """
    inflation = packet.derived_features.get("core_hicp_yoy")
    if inflation is None:
        inflation = packet.derived_features.get("hicp_yoy")
    target = packet.derived_features.get("target_mid")
    if inflation is None or target is None:
        return _result(packet, round_id, "taylor_rule", 0, "HICP inflation or deposit rate is unavailable.", 1 / 3)
    implied_rate = _EURO_NEUTRAL_REAL_RATE + inflation + 0.5 * (inflation - _EURO_INFLATION_TARGET)
    return _result(
        packet, round_id, "taylor_rule", _rate_step(implied_rate - target),
        f"The inflation-only Taylor rule implies a {implied_rate:.2f}% rate against a {target:.2f}% deposit rate.",
    )


BASELINES = (
    BaselinePredictor("always_hold", always_hold),
    BaselinePredictor("spread_2y_effr", spread_2y_effr),
    BaselinePredictor("taylor_rule", taylor_rule),
)

ECB_BASELINES = (
    BaselinePredictor("always_hold", always_hold),
    BaselinePredictor("spread_3m_dfr", spread_3m_dfr),
    BaselinePredictor("taylor_rule", ecb_taylor_rule),
)

BASELINES_BY_BANK = {"fed": BASELINES, "ecb": ECB_BASELINES}
