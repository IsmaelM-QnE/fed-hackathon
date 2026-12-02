from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from fed_pred.application.use_cases import BuildPointInTimeDataset, _lagged_rate_decision
from fed_pred.domain import ecb_features as ecb
from fed_pred.domain.banks import BANKS, ECB, FED
from fed_pred.domain.exceptions import DataFetchError
from fed_pred.domain.features import derive_features
from fed_pred.domain.leakage_guard import validate_packet_no_leakage
from fed_pred.domain.models import (
    FomcMeetingPacket, MacroVintagePoint, MarketObservation, RateDecision, RateDirection, StatementRef,
)
from fed_pred.entrypoints import cli
from fed_pred.entrypoints.api import create_app
from fed_pred.infrastructure.alfred_fred_client import AlfredFredClient
from fed_pred.infrastructure.baselines import ECB_BASELINES, ecb_taylor_rule, spread_3m_dfr
from fed_pred.infrastructure.ecb_scraper import EcbScraper, decision_links, statement_text
from fed_pred.infrastructure.storage import JsonPacketRepository, bank_paths

_ROOT = Path(__file__).resolve().parents[1]
_INDEX = """
<dt isoDate="2019-09-12"><div class="date">12 September 2019</div></dt>
<dd><div class="title"><a href="/press/pr/date/2019/html/ecb.mp190912~08de50b4d2.en.html">Monetary policy decisions</a></div>
<a lang="es" href="/press/pr/date/2019/html/ecb.mp190912~08de50b4d2.es.html">ES</a></dd>
<dt isoDate="2019-09-12"><div class="date">12 September 2019</div></dt>
<dd><div class="title"><a href="/press/pr/date/2019/html/ecb.pr190912~19ac2682ff.en.html">ECB introduces two-tier system</a></div></dd>
<dt isoDate="2019-10-10"><div class="date">10 October 2019</div></dt>
<dd><div class="title"><a href="/press/accounts/2019/html/ecb.mg191010~d8086505d0.en.html">Meeting of 11-12 September 2019</a></div></dd>
<dt isoDate="2019-07-25"><div class="date">25 July 2019</div></dt>
<dd><div class="title"><a href="/press/pr/date/2019/html/ecb.ds190725.en.pdf">Monetary policy decisions</a></div></dd>
<dt isoDate="2019-06-06"><div class="date">6 June 2019</div></dt>
<dd><div class="title"><a href="/press/pr/date/2019/html/pr190606.en.html">  Monetary policy
 decisions </a></div></dd>
"""
_RELEASE = """<main><div class="title"><h1>Monetary policy decisions</h1></div>
<div class="section"><p>12 September 2019</p><p>The deposit facility rate  will be
decreased by 10 basis points.</p><p>***</p><p>Reproduction is permitted provided that the source is acknowledged.</p></div>
<div class="address-box"><p>European Central Bank</p></div></main>"""


def test_decision_links_keep_only_english_rate_decision_releases() -> None:
    links = decision_links(_INDEX, 2019)
    assert links == {
        date(2019, 9, 12): "https://www.ecb.europa.eu/press/pr/date/2019/html/ecb.mp190912~08de50b4d2.en.html",
        date(2019, 6, 6): "https://www.ecb.europa.eu/press/pr/date/2019/html/pr190606.en.html",
    }
    with pytest.raises(DataFetchError):
        decision_links(_INDEX, 2018)


def test_statement_text_drops_separators_and_boilerplate() -> None:
    assert statement_text(_RELEASE) == (
        "12 September 2019\n\nThe deposit facility rate will be decreased by 10 basis points."
    )
    with pytest.raises(DataFetchError):
        statement_text("<main><p>outside section</p></main>")


def test_scraper_includes_previous_year_boundary_and_caches(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if "index_include" in request.url.path:
            year = int(request.url.path.split("/")[4])
            html = _INDEX.replace("2019", str(year)).replace("ecb.mp19", f"ecb.mp{year % 100}").replace("pr1906", f"pr{year % 100}06")
            return httpx.Response(200, text=html)
        return httpx.Response(200, text=_RELEASE)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        scraper = EcbScraper(client, tmp_path, first_year=2019, last_year=2019)
        statements = scraper.list_statements()
        first_call_count = len(calls)
        assert scraper.list_statements() == statements
    assert [item.meeting_date for item in statements] == [date(2018, 9, 12), date(2019, 6, 6), date(2019, 9, 12)]
    assert len(calls) == first_call_count


def test_lagged_label_uses_effective_date_without_crossing_next_meeting() -> None:
    decision = date(2019, 9, 12)
    targets = {decision + timedelta(days=offset): (-0.4, -0.4) for offset in range(-3, 6)}
    targets.update({decision + timedelta(days=offset): (-0.5, -0.5) for offset in range(6, 60)})
    dates = sorted(targets)
    label, pre_date, post_date = _lagged_rate_decision(decision, date(2019, 10, 24), targets, dates, 10)
    assert (label.delta_bps, label.direction) == (-10, RateDirection.CUT)
    assert (label.prev_upper, label.target_upper, label.target_lower) == (-0.4, -0.5, -0.5)
    assert (pre_date, post_date) == (decision - timedelta(days=1), decision + timedelta(days=10))
    # A next meeting inside the window caps the label before that meeting's own decision.
    capped, _, capped_post = _lagged_rate_decision(decision, decision + timedelta(days=5), targets, dates, 10)
    assert (capped.delta_bps, capped_post) == (0, decision + timedelta(days=4))
    with pytest.raises(DataFetchError):
        _lagged_rate_decision(date(2030, 1, 1), None, targets, dates, 10)


def _monthly(series_id: str, cutoff: date, latest: date, start: float, step: float) -> list[MacroVintagePoint]:
    period = latest.year * 12 + latest.month - 1
    return [
        MacroVintagePoint(series_id, date(*divmod(period - lag, 12)[:1], divmod(period - lag, 12)[1] + 1, 1), cutoff, start - lag * step)
        for lag in range(19)
    ]


def test_ecb_features_prefer_index_and_tolerate_missing_inputs() -> None:
    cutoff = date(2024, 6, 5)
    macro = {
        ecb.HICP_INDEX: _monthly(ecb.HICP_INDEX, cutoff, date(2024, 4, 1), 126.0, 0.25),
        ecb.HICP_YOY_OECD: [MacroVintagePoint(ecb.HICP_YOY_OECD, date(2024, 3, 1), cutoff, 9.9)],
    }
    market = {ecb.INTERBANK_3M: MarketObservation(ecb.INTERBANK_3M, date(2024, 4, 1), 3.9, cutoff)}
    features = ecb.derive_ecb_features(macro, market, 4.0)
    assert features["hicp_yoy"] == pytest.approx((126.0 / 123.0 - 1) * 100)
    assert features["spread_3m_target_mid"] == pytest.approx(-0.1)
    assert features["real_rate_proxy"] == pytest.approx(4.0 - features["hicp_yoy"])
    assert features["unrate_level"] is None and features["gdp_qoq_ann"] is None and features["eurusd"] is None
    assert ecb.hicp_source(macro).startswith(ecb.HICP_INDEX)

    fallback = ecb.derive_ecb_features({ecb.HICP_YOY_OECD: macro[ecb.HICP_YOY_OECD]}, {}, 4.0)
    assert fallback["hicp_yoy"] == 9.9
    assert ecb.hicp_source({ecb.HICP_YOY_OECD: macro[ecb.HICP_YOY_OECD]}).startswith(ecb.HICP_YOY_OECD)
    assert ecb.hicp_source({}) == "unavailable"
    assert set(features) == {spec.key for spec in ECB.features}


def test_profiles_describe_every_feature_and_series() -> None:
    fed_keys = set(derive_features({}, {}, 1.0))
    assert fed_keys == {spec.key for spec in FED.features}
    for profile in BANKS.values():
        listed = {spec.id for spec in profile.series}
        assert listed == {*profile.macro_series, *profile.market_series, *profile.target_series}
        assert {spec.group for spec in profile.features} <= {"inflation", "labour", "growth", "financial", "policy"}
        assert {spec.unit for spec in profile.features} <= {"%", "pp", "k", "index", "level"}
        assert all(set(spec.series) <= listed for spec in profile.features)


class EcbSources:
    """Fresh HICP, a stale unemployment vintage and no GDP vintage at all."""
    def __init__(self, dates: list[date], future_shift: int = 0) -> None:
        self.dates = dates
        self.future_shift = future_shift

    def list_statements(self) -> list[StatementRef]:
        return [StatementRef(day, "https://example.test/ecb", "Rates unchanged.") for day in self.dates]

    def fetch_daily(self, series_id: str) -> list[MarketObservation]:
        start = date(2019, 1, 1)
        return [
            MarketObservation(series_id, start + timedelta(days=offset), -0.4 if offset < 260 else -0.5)
            for offset in range(400)
        ]

    def fetch_vintage(self, series_id: str, vintage_date: date) -> list[MacroVintagePoint]:
        vintage = vintage_date + timedelta(days=self.future_shift)
        if series_id == ecb.REAL_GDP:
            return []
        if series_id == ecb.UNEMPLOYMENT:
            return [MacroVintagePoint(series_id, date(2017, 12, 1), vintage, 8.7)]
        if series_id == ecb.USD_PER_EUR:
            return [MacroVintagePoint(series_id, vintage_date - timedelta(days=2), vintage, 1.1)]
        return _monthly(series_id, vintage, date(vintage_date.year, vintage_date.month, 1) - timedelta(days=40), 105.0, 0.1)


def test_ecb_build_excludes_stale_series_and_keeps_exact_vintage(tmp_path: Path) -> None:
    dates = [date(2019, 7, 25), date(2019, 9, 12), date(2019, 10, 24)]
    sources = EcbSources(dates)
    repository = JsonPacketRepository(tmp_path / "ecb_packets.json")
    packets = BuildPointInTimeDataset(sources, sources, sources, repository, ECB).run()
    assert [packet.ground_truth.delta_bps for packet in packets] == [0, -10, 0]
    assert packets[1].ground_truth.target_upper == packets[1].ground_truth.target_lower == -0.5
    for packet in packets:
        validate_packet_no_leakage(packet)
        points = (*packet.macro_vintages, *packet.market_series)
        assert points and all(point.vintage_date == packet.cutoff_date for point in points)
        assert all(point.obs_date <= packet.cutoff_date for point in points)
        assert all(point.series_id != ecb.UNEMPLOYMENT for point in packet.macro_vintages)
        assert packet.derived_features["unrate_level"] is None
        assert packet.derived_features["gdp_qoq_ann"] is None
        assert packet.derived_features["hicp_yoy"] is not None
        assert packet.audit[f"latest_obs_{ecb.UNEMPLOYMENT}"] == "2017-12-01 (stale, excluded)"
        assert packet.audit[f"latest_obs_{ecb.REAL_GDP}"] == "unavailable"
        assert packet.audit["hicp_source"].startswith(ecb.HICP_INDEX)
    assert packets[1].prev_statement and packets[1].prev_statement.meeting_date == dates[0]
    assert packets[0].prev_statement is None


def test_ecb_build_rejects_future_vintage(tmp_path: Path) -> None:
    from fed_pred.domain.exceptions import LeakageViolationError
    sources = EcbSources([date(2019, 9, 12)], future_shift=1)
    with pytest.raises(LeakageViolationError):
        BuildPointInTimeDataset(sources, sources, sources, JsonPacketRepository(tmp_path / "p.json"), ECB).run()


def test_missing_vintage_is_cached_as_unavailable_only_for_sparse_series(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("fed_pred.infrastructure._http.sleep", lambda _: None)
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["id"])
        return httpx.Response(404, text="")

    day = date(2015, 1, 21)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        source = AlfredFredClient(
            client, tmp_path / "alfred", tmp_path / "fred", ECB.vintage_series, ECB.target_series, tuple(ECB.sparse_series),
        )
        assert source.fetch_vintage(ecb.REAL_GDP, day) == []
        assert source.fetch_vintage(ecb.REAL_GDP, day) == []
        assert calls == [ecb.REAL_GDP]
        with pytest.raises(DataFetchError):
            source.fetch_vintage("UNRATE", day)
        strict = AlfredFredClient(client, tmp_path / "strict", tmp_path / "fred")
        with pytest.raises(DataFetchError):
            strict.fetch_vintage("UNRATE", day)


def _ecb_packet(features: dict[str, float | None]) -> FomcMeetingPacket:
    decision, cutoff = date(2024, 6, 6), date(2024, 6, 5)
    return FomcMeetingPacket(
        "M-001", decision, cutoff, RateDecision(decision, 3.75, 3.75, 4.0, 4.0, -25, RateDirection.CUT),
        StatementRef(date(2024, 4, 11), "https://example.test/ecb", "Rates unchanged."),
        (MacroVintagePoint(ecb.HICP_INDEX, date(2024, 4, 1), cutoff, 126.0),),
        (MarketObservation(ecb.USD_PER_EUR, date(2024, 5, 31), 1.08, cutoff),),
        features, {"macro_vintage_date": cutoff.isoformat()},
    )


def test_ecb_baselines_step_and_fall_back_to_hold() -> None:
    packet = _ecb_packet({"spread_3m_target_mid": -0.3, "core_hicp_yoy": 2.7, "hicp_yoy": 2.4, "target_mid": 4.0})
    assert spread_3m_dfr(packet).delta_bps == -25
    # 0 + 2.7 + 0.5 * 0.7 = 3.05 against a 4.00 deposit rate.
    assert ecb_taylor_rule(packet).delta_bps == -25
    headline_only = _ecb_packet({"hicp_yoy": 10.0, "target_mid": 0.0})
    assert ecb_taylor_rule(headline_only).direction == RateDirection.HIKE
    empty = _ecb_packet({"target_mid": 4.0})
    for rule in (spread_3m_dfr, ecb_taylor_rule):
        result = rule(empty)
        assert (result.direction, result.confidence) == (RateDirection.HOLD, pytest.approx(1 / 3))
    assert [predictor.model_name for predictor in ECB_BASELINES] == ["always_hold", "spread_3m_dfr", "taylor_rule"]


def test_api_serves_each_bank_from_its_own_files(tmp_path: Path) -> None:
    packet = _ecb_packet({"hicp_yoy": 2.4, "target_mid": 4.0})
    JsonPacketRepository(bank_paths(tmp_path, "ecb").packets).save([packet])
    assert cli.main(["--root", str(tmp_path), "--bank", "ecb", "run-baselines"]) == 0
    assert cli.main(["--root", str(tmp_path), "--bank", "ecb", "evaluate"]) == 0
    assert (tmp_path / "results/ecb/evaluation.json").exists()

    client = TestClient(create_app(tmp_path))
    meetings = client.get("/api/meetings", params={"bank": "ecb"}).json()["meetings"]
    assert [item["meeting_id"] for item in meetings] == ["M-001"]
    assert meetings[0]["prev_statement_date"] == "2024-04-11"
    assert len(meetings[0]["predictions"]) == 3
    detail = client.get("/api/meetings/M-001", params={"bank": "ecb"}).json()
    assert detail["prompts"] == {}
    assert detail["packet"]["ground_truth"]["target_upper"] == 3.75
    assert client.get("/api/evaluation", params={"bank": "ecb"}).json()["total_meetings"] == 1
    assert client.get("/api/state", params={"bank": "ecb"}).json()["run_state"] == {}
    # The Fed workspace is empty here, and an unknown bank is rejected.
    assert client.get("/api/meetings").json() == {"meetings": []}
    assert client.get("/api/evaluation").json()["total_meetings"] == 0
    assert client.get("/api/meetings", params={"bank": "boj"}).status_code == 404

    banks = {item["code"]: item for item in client.get("/api/banks").json()["banks"]}
    assert list(banks) == ["fed", "ecb"]
    assert set(banks["ecb"]) == {
        "code", "name", "body", "region", "rate_label", "rate_kind", "meetings", "first_decision",
        "last_decision", "has_ai", "data_notes", "features", "series",
    }
    assert (banks["ecb"]["meetings"], banks["ecb"]["first_decision"], banks["ecb"]["has_ai"]) == (1, "2024-06-06", False)
    assert (banks["fed"]["meetings"], banks["fed"]["first_decision"], banks["fed"]["rate_kind"]) == (0, None, "range")
    assert banks["ecb"]["rate_kind"] == "single"
    assert set(banks["ecb"]["features"][0]) == {"key", "label", "group", "unit", "decimals", "series", "description"}
    assert set(banks["ecb"]["series"][0]) == {"id", "label", "kind", "source"}


def test_cli_refuses_isolated_predictor_for_ecb(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--root", str(tmp_path), "--bank", "ecb", "run-predictor"])
    assert exit_info.value.code == 1


@pytest.mark.skipif(not bank_paths(_ROOT, "ecb").packets.exists(), reason="ECB dataset has not been built")
def test_committed_ecb_dataset_is_point_in_time() -> None:
    packets = JsonPacketRepository(bank_paths(_ROOT, "ecb").packets).load()
    assert len(packets) >= 80
    for packet in packets:
        validate_packet_no_leakage(packet)
        assert packet.cutoff_date == packet.decision_date - timedelta(days=1)
        assert packet.ground_truth.target_upper == packet.ground_truth.target_lower
        points = (*packet.macro_vintages, *packet.market_series)
        assert all(point.vintage_date == packet.cutoff_date and point.obs_date <= packet.cutoff_date for point in points)
        assert packet.prev_statement is not None and packet.prev_statement.meeting_date < packet.decision_date
    by_date = {packet.decision_date: packet.ground_truth.delta_bps for packet in packets}
    assert (by_date[date(2015, 12, 3)], by_date[date(2019, 9, 12)]) == (-10, -10)
    assert (by_date[date(2022, 7, 21)], by_date[date(2024, 6, 6)]) == (50, -25)
