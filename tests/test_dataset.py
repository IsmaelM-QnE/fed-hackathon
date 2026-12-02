from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from fed_pred.application.use_cases import BuildPointInTimeDataset
from fed_pred.domain.anonymizer import build_anonymized_prompt
from fed_pred.domain.exceptions import DataFetchError, LeakageViolationError
from fed_pred.domain.features import MACRO_SERIES, MARKET_SERIES, TARGET_SERIES
from fed_pred.domain.models import MacroVintagePoint, MarketObservation, RateDirection, StatementRef
from fed_pred.infrastructure.storage import JsonPacketRepository


class SourceFixture:
    def __init__(
        self, dates: list[date], targets: dict[date, tuple[float, float]], vintage_shift_days: int = 0,
        shifted_series: str = "CPIAUCSL",
    ) -> None:
        self.dates = dates
        self.targets = targets
        self.vintage_shift_days = vintage_shift_days
        self.shifted_series = shifted_series
        self.vintage_calls: list[tuple[str, date]] = []

    def list_statements(self) -> list[StatementRef]:
        return [StatementRef(day, "https://example.test/fed", "Inflation remains above target.") for day in self.dates]

    def fetch_daily(self, series_id: str) -> list[MarketObservation]:
        index = TARGET_SERIES.index(series_id)
        return [MarketObservation(series_id, day, bounds[index]) for day, bounds in self.targets.items()]

    def fetch_vintage(self, series_id: str, vintage_date: date) -> list[MacroVintagePoint]:
        self.vintage_calls.append((series_id, vintage_date))
        shift = self.vintage_shift_days if series_id == self.shifted_series else 0
        vintage = vintage_date + timedelta(days=shift)
        levels = {
            "DGS2": 4.0, "DGS10": 3.9, "EFFR": 5.33, "DFF": 5.35,
            "T10Y2Y": -0.1, "VIXCLS": 18.0, "BAA10Y": 1.8,
        }
        if series_id in levels:
            lag = timedelta(days=1 if series_id == "EFFR" else 0)
            return [MacroVintagePoint(series_id, vintage_date - lag, vintage, levels[series_id])]
        period = vintage_date.year * 12 + vintage_date.month - 2
        points = []
        for lag in range(19):
            month_period = period - lag
            year, month = divmod(month_period, 12)
            if series_id == "GDPC1" and month % 3:
                continue
            value = {"UNRATE": 4.2 - lag * 0.1, "PAYEMS": 150_000 - lag * 110}.get(series_id, 140 - lag)
            points.append(MacroVintagePoint(series_id, date(year, month + 1, 1), vintage, value))
        return points


def test_build_uses_effective_date_labels_and_prior_statement(tmp_path: Path) -> None:
    march = date(2020, 3, 3)
    september = date(2024, 9, 18)
    prior = date(2014, 12, 17)
    sources = SourceFixture([september, march, prior], {
        date(2020, 3, 2): (1.75, 1.5), march: (1.75, 1.5),
        date(2020, 3, 4): (1.25, 1), date(2020, 3, 5): (0.25, 0),
        date(2024, 9, 16): (5.5, 5.25), september: (5.5, 5.25),
        date(2024, 9, 19): (5, 4.75),
    })
    repository = JsonPacketRepository(tmp_path / "fomc_packets.json")
    packets = BuildPointInTimeDataset(sources, sources, sources, repository).run()
    assert repository.load() == packets
    assert [packet.meeting_id for packet in packets] == ["M-001", "M-002"]
    assert [packet.ground_truth.delta_bps for packet in packets] == [-50, -50]
    assert [packet.ground_truth.direction for packet in packets] == [RateDirection.CUT, RateDirection.CUT]
    assert [packet.prev_statement.meeting_date for packet in packets if packet.prev_statement] == [prior, march]
    assert packets[0].audit["post_target_obs_date"] == "2020-03-04"
    assert packets[1].audit["pre_target_obs_date"] == "2024-09-16"
    assert packets[1].audit["post_target_obs_date"] == "2024-09-19"
    assert set(sources.vintage_calls) == {
        (series_id, packet.cutoff_date) for series_id in (*MACRO_SERIES, *MARKET_SERIES) for packet in packets
    }

    later = packets[1]
    assert later.derived_features == pytest.approx({
        "headline_cpi_yoy": (140 / 128 - 1) * 100,
        "core_cpi_yoy": (140 / 128 - 1) * 100,
        "core_pce_yoy": (140 / 128 - 1) * 100,
        "core_pce_3m_ann": ((140 / 137) ** 4 - 1) * 100,
        "unrate_level": 4.2, "unrate_3m_chg": 0.3, "payems_3m_avg": 110,
        "gdp_qoq_ann": ((139 / 136) ** 4 - 1) * 100,
        "effr_level": 5.33, "dgs2": 4.0, "dgs10": 3.9, "t10y2y": -0.1,
        "vix": 18, "baa10y": 1.8, "target_mid": 5.375, "spread_2y_target_mid": -1.375,
        "real_rate_proxy": 5.33 - (140 / 128 - 1) * 100,
    })
    assert all(point.obs_date <= later.cutoff_date for point in later.market_series)
    assert all(point.vintage_date == later.cutoff_date for point in later.market_series)
    effr = next(point for point in later.market_series if point.series_id == "EFFR")
    assert effr.obs_date == later.cutoff_date - timedelta(days=1)
    assert all(point.vintage_date == later.cutoff_date for point in later.macro_vintages)
    prompt = build_anonymized_prompt(later, "v2")
    assert "- unrate_level (pp): 3m delta 0.3, 6m delta 0.6" in prompt
    assert "- payems_3m_avg (thousand jobs per month): 3m delta 0, 6m delta 0" in prompt


def test_label_fallback_cannot_cross_the_next_decision(tmp_path: Path) -> None:
    day = date(2024, 9, 18)
    sources = SourceFixture([day, day + timedelta(days=1)], {
        day - timedelta(days=1): (5.5, 5.25),
        day: (5.25, 5),
        day + timedelta(days=1): (5, 4.75),
        day + timedelta(days=2): (4.75, 4.5),
    })
    repository = JsonPacketRepository(tmp_path / "fomc_packets.json")
    first, second = BuildPointInTimeDataset(sources, sources, sources, repository).run()
    assert first.ground_truth.delta_bps == -25
    assert first.audit["post_target_obs_date"] == "2024-09-18"
    assert second.ground_truth.delta_bps == -50


def test_target_fallback_and_missing_range(tmp_path: Path) -> None:
    day = date(2024, 9, 18)
    sources = SourceFixture([day], {
        day - timedelta(days=1): (5.5, 5.25), day + timedelta(days=2): (5, 4.75),
    })
    repository = JsonPacketRepository(tmp_path / "fomc_packets.json")
    builder = BuildPointInTimeDataset(sources, sources, sources, repository)
    assert builder.run()[0].audit["post_target_obs_date"] == "2024-09-20"
    del sources.targets[day + timedelta(days=2)]
    with pytest.raises(DataFetchError, match="post-decision"):
        builder.run()
    assert repository.load()[0].ground_truth.delta_bps == -50


def test_ground_truth_retains_large_emergency_move(tmp_path: Path) -> None:
    day = date(2020, 3, 15)
    sources = SourceFixture([day], {
        date(2020, 3, 14): (1.25, 1),
        day: (1.25, 1),
        date(2020, 3, 16): (0.25, 0),
    })
    repository = JsonPacketRepository(tmp_path / "fomc_packets.json")
    packet, = BuildPointInTimeDataset(sources, sources, sources, repository).run()
    assert packet.ground_truth.delta_bps == -100
    assert packet.ground_truth.direction == RateDirection.CUT


@pytest.mark.parametrize("shift", [-1, 1])
@pytest.mark.parametrize("series_id", ["CPIAUCSL", "EFFR"])
def test_build_requires_exact_cutoff_vintage(tmp_path: Path, shift: int, series_id: str) -> None:
    day = date(2024, 9, 18)
    sources = SourceFixture([day], {
        day - timedelta(days=1): (5.5, 5.25), day + timedelta(days=1): (5, 4.75),
    }, vintage_shift_days=shift, shifted_series=series_id)
    repository = JsonPacketRepository(tmp_path / "fomc_packets.json")
    with pytest.raises(LeakageViolationError, match="vintage"):
        BuildPointInTimeDataset(sources, sources, sources, repository).run()
    assert not repository.path.exists()
