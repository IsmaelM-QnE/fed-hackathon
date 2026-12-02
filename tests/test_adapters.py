from __future__ import annotations

import json
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import Mock

import httpx
import pytest

from fed_pred.domain.anonymizer import build_anonymized_prompt
from fed_pred.domain.exceptions import DataFetchError, LeakageViolationError, PredictionError
from fed_pred.domain.features import TARGET_SERIES
from fed_pred.domain.leakage_guard import validate_anonymized_prompt
from fed_pred.domain.models import FomcMeetingPacket, RateDirection
from fed_pred.entrypoints import cli
from fed_pred.infrastructure import _http, codex_predictor
from fed_pred.infrastructure.alfred_fred_client import AlfredFredClient
from fed_pred.infrastructure.codex_predictor import CodexPredictor
from fed_pred.infrastructure.fed_scraper import FedScraper
from fed_pred.infrastructure.storage import JsonEvaluationRepository, JsonlPredictionCheckpointStore, JsonPacketRepository

_SCHEMA = Path(__file__).resolve().parents[1] / "schemas/prediction_schema.json"


def _release_link(day: str, label: str = "Statement") -> str:
    return f'<a href="/newsevents/pressreleases/monetary{day}a.htm">{label}</a>'


def _historical_panel(heading: str, *links: str) -> str:
    return f'<div class="panel panel-default"><div class="panel-heading">{heading}</div>{"".join(links)}</div>'


def _calendar_meeting(day: str) -> str:
    return f'<div class="fomc-meeting"><div>Statement: {_release_link(day, "HTML")}</div></div>'


def test_scraper_filters_sorts_extracts_and_caches_statements(tmp_path: Path) -> None:
    calls: list[str] = []
    extras = {
        2019: _historical_panel("October 11 (notation vote)", _release_link("20191011", "Press Release")),
        2020: "".join((
            _historical_panel("March 2 (unscheduled) Meeting", _release_link("20200303")),
            _historical_panel("March 15 (unscheduled) Meeting", _release_link("20200315", "Statement (HTML)")),
            _historical_panel("March 23 (notation vote) Meeting", _release_link("20200323")),
            _historical_panel("March 31 (notation vote)", _release_link("20200331", "Press Release")),
            _historical_panel("August 27 Meeting", _release_link("20200827", "Statement on Longer-Run Goals")),
        )),
    }

    def respond(request: httpx.Request) -> httpx.Response:
        filename = request.url.path.rsplit("/", 1)[-1]
        calls.append(filename)
        if filename.startswith("fomchistorical"):
            year = int(filename.removeprefix("fomchistorical").removesuffix(".htm"))
            html = _historical_panel(f"December Meeting - {year}", _release_link(f"{year}1218"))
            return httpx.Response(200, text=html + extras.get(year, ""))
        if filename == "fomccalendars.htm":
            html = "".join(_calendar_meeting(f"{year}1218") for year in (2026, 2025, 2023, 2024, 2022, 2021))
            html += (
                f'<div class="fomc-meeting">22 (notation vote)<div>Statement: {_release_link("20250822", "HTML")}</div></div>'
                f'<div class="fomc-meeting"><div>Minutes: {_release_link("20250801", "HTML")}</div>'
                f'<div>Statement: {_release_link("20250802", "PDF")}</div></div>'
            )
            return httpx.Response(200, text=html)
        return httpx.Response(
            200, text="<p>Outside article</p><div id='article'><p>For immediate release</p>"
                      "<p>Expected growth remains <em>strong</em>.</p><div><p>Inflation eased.</p></div></div>",
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        scraper = FedScraper(http, tmp_path)
        statements = scraper.list_statements()
        expected = [date(year, 12, 18) for year in range(2014, 2026)]
        assert [statement.meeting_date for statement in statements] == sorted([
            *expected, date(2020, 3, 3), date(2020, 3, 15),
        ])
        assert statements[-1].url.endswith("/monetary20251218a.htm")
        assert statements[-1].text == "Expected growth remains strong.\n\nInflation eased."
        assert len(calls) == 22
        assert scraper.list_statements() == statements
        assert len(calls) == 22
        assert (tmp_path / "fomccalendars.htm").is_file()
        assert (tmp_path / "monetary20251218a.htm").is_file()


def test_vintage_and_daily_csv_headers_dates_and_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[httpx.URL] = []
    sleeper = Mock()
    monkeypatch.setattr(_http, "sleep", sleeper)
    cutoff = date(2024, 9, 17)

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.url)
        if len(calls) == 1:
            return httpx.Response(503)
        if request.url.host.startswith("alfred"):
            assert request.url.params == httpx.QueryParams({"id": "UNRATE", "vintage_date": "2024-09-17"})
            return httpx.Response(200, text="observation_date,UNRATE_20240917\n2024-08-01,4.2\n2024-09-01,.\n")
        assert request.url.params == httpx.QueryParams({"id": "DFEDTARU"})
        return httpx.Response(200, text="DATE,DFEDTARU\n2024-09-19,5.0\n2024-09-17,5.5\n")

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = AlfredFredClient(http, tmp_path / "alfred", tmp_path / "fred")
        vintages = client.fetch_vintage("UNRATE", cutoff)
        assert vintages[0].vintage_date == cutoff
        assert vintages[0].obs_date == date(2024, 8, 1)
        assert vintages[0].value == 4.2 and len(vintages) == 1
        assert client.fetch_vintage("UNRATE", cutoff) == vintages
        daily = client.fetch_daily("DFEDTARU")
        assert [point.value for point in daily] == [5.5, 5.0]
        assert client.fetch_daily("DFEDTARU") == daily
        with pytest.raises(DataFetchError, match="Unsupported FRED series"):
            client.fetch_daily("DGS2")
        assert len(calls) == 3
        sleeper.assert_called_once_with(1)


def test_effr_vintage_excludes_next_days_publication(tmp_path: Path) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "alfred.stlouisfed.org"
        assert request.url.params["id"] == "EFFR"
        vintage = request.url.params["vintage_date"]
        rows = "2019-09-16,2.25\n" + ("2019-09-17,2.30\n" if vintage == "2019-09-18" else "")
        return httpx.Response(200, text=f"DATE,EFFR_{vintage}\n{rows}")

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = AlfredFredClient(http, tmp_path / "alfred", tmp_path / "fred")
        assert client.fetch_vintage("EFFR", date(2015, 12, 15)) == []
        assert client.fetch_vintage("EFFR", date(2019, 9, 17))[-1].obs_date == date(2019, 9, 16)
        assert client.fetch_vintage("EFFR", date(2019, 9, 18))[-1].obs_date == date(2019, 9, 17)


@pytest.mark.parametrize("header,day,error", [
    ("UNRATE", "2024-08-01", DataFetchError),
    ("UNRATE_20240918", "2024-08-01", DataFetchError),
    ("UNRATE_20240917", "2024-09-18", LeakageViolationError),
])
def test_invalid_vintage_is_never_cached(tmp_path: Path, header: str, day: str, error: type[Exception]) -> None:
    with httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, text=f"DATE,{header}\n{day},4.2\n")
    )) as http:
        client = AlfredFredClient(http, tmp_path / "alfred", tmp_path / "fred")
        with pytest.raises(error):
            client.fetch_vintage("UNRATE", date(2024, 9, 17))
    assert not list(tmp_path.rglob("*.csv"))


def _codex_output(**overrides: object) -> str:
    payload = {
        "direction": "cut", "delta_bps": -50, "confidence": 0.75,
        "key_drivers": ["Inflation eased"], "reasoning": "Prior statement and market conditions favor a cut.",
        **overrides,
    }
    return "\n".join(json.dumps(event) for event in [
        {"type": "item.completed", "item": {"type": "reasoning", "text": "Assess"} },
        {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(payload)}},
        {"type": "turn.completed", "usage": {"input_tokens": 200, "cached_input_tokens": 50, "output_tokens": 35}},
    ])


def test_codex_adapter_isolates_prompt_and_retries_rate_limits(
    monkeypatch: pytest.MonkeyPatch, packet: FomcMeetingPacket,
) -> None:
    prompts = []
    directories = []
    sleeper = Mock()
    monkeypatch.setattr(codex_predictor, "sleep", sleeper)

    def run(command: list[str], *, cwd: str, input: str, **kwargs: object) -> CompletedProcess[str]:
        prompts.append(input)
        directories.append(Path(cwd))
        validate_anonymized_prompt(input)
        assert list(Path(cwd).iterdir()) == []
        assert Path.cwd() != Path(cwd)
        assert Path(cwd).name.startswith("fed_pred_isolated_")
        assert command[0:4] == ["codex", "exec", "--sandbox", "read-only"]
        assert "--ephemeral" in command
        assert "--ignore-user-config" in command
        assert "--skip-git-repo-check" in command
        assert '--disable' in command and 'shell_tool' in command
        assert 'web_search="disabled"' in command
        assert command[command.index("--output-schema") + 1] == str(_SCHEMA)
        assert command[-3:] == ["-C", cwd, "-"]
        assert "-50" not in input.split("Previous statement")[0]
        if len(prompts) == 1:
            return CompletedProcess(command, 1, "", "HTTP 429 Too Many Requests")
        if len(prompts) == 2:
            return CompletedProcess(command, 1, '{"type":"turn.failed","error":{"message":"rate_limit_exceeded"}}', "")
        assert packet.decision_date.isoformat() not in input
        assert "-100" in input
        return CompletedProcess(command, 0, _codex_output(delta_bps=-100), "")

    monkeypatch.setattr(codex_predictor.subprocess, "run", run)
    result = CodexPredictor("model", _SCHEMA, prompt_version="v2").predict(packet, "round_2")
    assert result.key == ("round_2", "model", packet.meeting_id)
    assert result.direction == RateDirection.CUT and result.delta_bps == -100
    assert result.delta_bps in json.loads(_SCHEMA.read_text())["properties"]["delta_bps"]["enum"]
    assert (result.decision_date, result.prompt_version) == (packet.decision_date, "v2")
    assert result.confidence == 0.75
    assert (result.input_tokens, result.cached_input_tokens, result.output_tokens) == (200, 50, 35)
    assert "3m delta" in prompts[0]
    assert all(prompt == prompts[0] for prompt in prompts)
    assert result.prompt_hash == sha256(prompts[0].encode("utf-8")).hexdigest()
    assert not any(directory.exists() for directory in directories)
    assert [call.args[0] for call in sleeper.call_args_list] == [10, 20]


def test_codex_adapter_stops_after_bounded_backoff(
    monkeypatch: pytest.MonkeyPatch, packet: FomcMeetingPacket,
) -> None:
    sleeper = Mock()
    process = Mock(return_value=CompletedProcess([], 1, "", "rate limit"))
    monkeypatch.setattr(codex_predictor, "sleep", sleeper)
    monkeypatch.setattr(codex_predictor.subprocess, "run", process)
    with pytest.raises(PredictionError, match="persisted"):
        CodexPredictor("model", _SCHEMA).predict(packet, "round_1")
    assert process.call_count == 5
    assert [call.args[0] for call in sleeper.call_args_list] == [10, 20, 40, 80]


def test_codex_does_not_repeat_a_completed_turn(
    monkeypatch: pytest.MonkeyPatch, packet: FomcMeetingPacket,
) -> None:
    notice = json.dumps({"type": "error", "message": "Retrying after temporary rate limit"})
    process = Mock(return_value=CompletedProcess([], 0, f"{notice}\n{_codex_output()}", ""))
    monkeypatch.setattr(codex_predictor.subprocess, "run", process)
    assert CodexPredictor("model", _SCHEMA).predict(packet, "round_1").delta_bps == -50
    process.assert_called_once()


@pytest.mark.parametrize("overrides", [
    {"delta_bps": 50}, {"delta_bps": -125}, {"delta_bps": -50.0}, {"confidence": True},
    {"confidence": 1.1}, {"confidence": float("nan")}, {"key_drivers": []}, {"extra": "field"},
])
def test_codex_adapter_rejects_invalid_prediction(
    monkeypatch: pytest.MonkeyPatch, packet: FomcMeetingPacket, overrides: dict[str, object],
) -> None:
    process = Mock(return_value=CompletedProcess([], 0, _codex_output(**overrides), ""))
    monkeypatch.setattr(codex_predictor.subprocess, "run", process)
    with pytest.raises(PredictionError, match="Invalid Codex prediction"):
        CodexPredictor("model", _SCHEMA).predict(packet, "round_1")
    process.assert_called_once()


def test_cli_workflow_writes_requested_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        filename = request.url.path.rsplit("/", 1)[-1]
        if filename.startswith("fomchistorical"):
            year = int(filename.removeprefix("fomchistorical").removesuffix(".htm"))
            return httpx.Response(200, text=_historical_panel("December Meeting", _release_link(f"{year}1218")))
        if filename == "fomccalendars.htm":
            return httpx.Response(200, text="".join(_calendar_meeting(f"{year}1218") for year in range(2021, 2026)))
        if filename.startswith("monetary"):
            return httpx.Response(200, text='<div id="article"><p>Inflation has moderated.</p></div>')
        series_id = request.url.params["id"]
        if filename == "alfredgraph.csv":
            vintage = request.url.params["vintage_date"]
            return httpx.Response(200, text=f"DATE,{series_id}_{vintage}\n{vintage[:4]}-11-01,3\n")
        assert series_id in TARGET_SERIES
        level = 5.25 if series_id == "DFEDTARU" else 5
        rows = [f"{year}-12-{day},{level}" for year in range(2015, 2026) for day in (17, 19)]
        return httpx.Response(200, text="\n".join((f"DATE,{series_id}", *rows)))

    mock_http = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(cli.httpx, "Client", lambda **kwargs: mock_http)
    runner = Mock(return_value=CompletedProcess([], 0, _codex_output(), ""))
    monkeypatch.setattr(codex_predictor.subprocess, "run", runner)
    schema = tmp_path / "schemas/prediction_schema.json"
    schema.parent.mkdir()
    schema.write_bytes(_SCHEMA.read_bytes())

    root = ["--root", str(tmp_path)]
    assert cli.main([*root, "build-dataset"]) == 0
    packets = JsonPacketRepository(tmp_path / "data/pit/fomc_packets.json").load()
    assert len(packets) == 11
    for index, packet in enumerate(packets):
        assert packet.cutoff_date == packet.decision_date - timedelta(days=1)
        assert all(point.vintage_date == packet.cutoff_date for point in (*packet.macro_vintages, *packet.market_series))
        assert packet.prev_statement is not None
        if index:
            assert packet.prev_statement.meeting_date == packets[index - 1].decision_date
        for version in ("v1", "v2"):
            validate_anonymized_prompt(build_anonymized_prompt(packet, version))
    early_market = {point.series_id: point.value for point in packets[0].market_series}
    assert "EFFR" not in early_market
    assert packets[0].derived_features["effr_level"] == early_market["DFF"]

    assert cli.main([*root, "run-baselines"]) == 0
    command = [*root, "run-predictor", "--round-id", "round_2", "--max-meetings", "1"]
    assert cli.main(command) == 0
    assert cli.main(command) == 0
    assert cli.main([*root, "evaluate"]) == 0

    assert runner.call_count == 2
    assert all("3m delta" in call.kwargs["input"] for call in runner.call_args_list)
    assert len(JsonlPredictionCheckpointStore(tmp_path / "artifacts/predictions_cache.jsonl").load()) == 35
    evaluations = JsonEvaluationRepository(tmp_path / "results")
    assert evaluations.load_run_state()["completed_meetings"] == 2
    assert evaluations.load_run_state()["input_tokens"] == 400
    assert evaluations.load_evaluation()["total_meetings"] == 11
    assert len(evaluations.load_error_analysis()["models"]) == 4
