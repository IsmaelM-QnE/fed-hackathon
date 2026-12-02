from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from fed_pred.domain.models import (
    FomcMeetingPacket, MacroVintagePoint, MarketObservation, RateDecision, RateDirection, StatementRef,
)


@pytest.fixture
def packet() -> FomcMeetingPacket:
    decision = date(2024, 9, 18)
    cutoff = date(2024, 9, 17)
    labels = RateDecision(decision, 5.0, 4.75, 5.5, 5.25, -50, RateDirection.CUT)
    statement = StatementRef(
        date(2024, 7, 31), "https://example.test/monetary20240731a.htm",
        "In July 2024, conditions improved. On 17 de septiembre de 2024, inflation eased. "
        "Rates may move; note Jerome H. Powell and Janet L. Yellen.\n\n"
        "Voting for the monetary policy action were Susan Testmember and John Example.\n\n"
        "Voting against the action was another member.",
    )
    vintages = (MacroVintagePoint("UNRATE", date(2024, 8, 1), cutoff, 4.2),)
    market = (MarketObservation("DGS2", cutoff, 3.6, cutoff), MarketObservation("EFFR", cutoff, 5.33, cutoff))
    return FomcMeetingPacket(
        "M-042", decision, cutoff, labels, statement, vintages, market,
        {"dgs2": 3.6, "effr_level": 5.33, "core_pce_yoy": 2.7, "unrate_level": 4.2,
         "target_mid": 5.375, "t10y2y": -0.5, "real_rate_proxy": 2.63},
        {"post_target_obs_date": "2024-09-19", "internal_notes": "Secret label instructions"},
    )


@pytest.fixture
def meeting_packets(packet: FomcMeetingPacket) -> list[FomcMeetingPacket]:
    dates_and_deltas = ((date(2024, 7, 31), 0), (date(2024, 9, 18), -50), (date(2024, 11, 7), -25))
    return [
        replace(
            packet,
            meeting_id=f"M-{index:03d}",
            decision_date=day,
            cutoff_date=date.fromordinal(day.toordinal() - 1),
            ground_truth=RateDecision(day, 5.25 + delta / 100, 5 + delta / 100, 5.25, 5,
                                      delta, RateDirection.from_delta(delta)),
            prev_statement=None, macro_vintages=(), market_series=(),
        )
        for index, (day, delta) in enumerate(dates_and_deltas, start=1)
    ]
