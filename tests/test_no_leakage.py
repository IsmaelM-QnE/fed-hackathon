from __future__ import annotations

import ast
import re
from dataclasses import replace
from pathlib import Path

import pytest

from fed_pred.domain.anonymizer import build_anonymized_prompt, scrub_text
from fed_pred.domain.exceptions import LeakageViolationError
from fed_pred.domain.leakage_guard import assert_no_future_dates, validate_anonymized_prompt, validate_packet_no_leakage
from fed_pred.domain.models import FomcMeetingPacket, StatementRef

_ROOT = Path(__file__).resolve().parents[1]
_FORBIDDEN = (
    "os", "pathlib", "subprocess", "httpx", "urllib", "requests", "pandas", "sklearn", "fastapi",
    "fed_pred.application", "fed_pred.infrastructure", "fed_pred.entrypoints",
)
_MONTHS = (
    "January February March April May June July August September October November December "
    "Jan Feb Mar Apr Jun Jul Aug Sep Sept Oct Nov Dec "
    "enero febrero marzo abril mayo junio julio agosto septiembre setiembre octubre noviembre diciembre"
).split()
_CHAIRS = ("Yellen", "Powell", "Bernanke", "Greenspan")


def test_domain_imports_no_forbidden_modules() -> None:
    violations = []
    domain = _ROOT / "src/fed_pred/domain"
    for path in domain.rglob("*.py"):
        package = ("fed_pred", "domain", *path.relative_to(domain).parts[:-1])
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                relative_base = package[:len(package) + 1 - node.level] if node.level else ()
                module = ".".join(part for part in (*relative_base, node.module) if part)
                imports = [module, *(f"{module}.{alias.name}" for alias in node.names)]
            else:
                continue
            for name in imports:
                if any(name == prefix or name.startswith(f"{prefix}.") for prefix in _FORBIDDEN):
                    violations.append(f"{path.name}:{node.lineno}: {name}")
    assert not violations


@pytest.mark.parametrize("violation", [
    "cutoff", "macro_observation", "macro_vintage", "market_observation", "market_vintage", "statement",
])
def test_packet_rejects_future_data(packet: FomcMeetingPacket, violation: str) -> None:
    future = packet.decision_date
    match violation:
        case "cutoff":
            packet = replace(packet, cutoff_date=future)
        case "macro_observation":
            packet = replace(packet, macro_vintages=(replace(packet.macro_vintages[0], obs_date=future),))
        case "macro_vintage":
            packet = replace(packet, macro_vintages=(replace(packet.macro_vintages[0], vintage_date=future),))
        case "market_observation":
            packet = replace(packet, market_series=(replace(packet.market_series[0], obs_date=future),))
        case "market_vintage":
            packet = replace(packet, market_series=(replace(packet.market_series[0], vintage_date=future),))
        case "statement":
            packet = replace(packet, prev_statement=StatementRef(future, "url", "current statement"))
    with pytest.raises(LeakageViolationError):
        validate_packet_no_leakage(packet)
    with pytest.raises(LeakageViolationError):
        build_anonymized_prompt(packet)


def test_cutoff_day_is_inclusive(packet: FomcMeetingPacket) -> None:
    cutoff = packet.cutoff_date
    valid = replace(packet, prev_statement=StatementRef(cutoff, "url", "previous statement"))
    assert_no_future_dates(cutoff, (cutoff,), (cutoff,))
    validate_packet_no_leakage(valid)


def test_packet_rejects_unvintaged_market_data(packet: FomcMeetingPacket) -> None:
    legacy = replace(packet, market_series=(replace(packet.market_series[0], vintage_date=None),))
    with pytest.raises(LeakageViolationError, match="exact cutoff vintage"):
        validate_packet_no_leakage(legacy)


@pytest.mark.parametrize("identifier", [*_MONTHS, *_CHAIRS, *map(str, range(1990, 2030)), "2099"])
def test_prompt_rejects_and_scrubs_temporal_identifier(identifier: str) -> None:
    original = f"Earlier: {identifier.upper()}."
    with pytest.raises(LeakageViolationError):
        validate_anonymized_prompt(original)
    validate_anonymized_prompt(scrub_text(original))
    assert identifier.upper() not in scrub_text(original)


@pytest.mark.parametrize("calendar_date", ["2024-09-18", "2024‑09‑18", "18/09/24", "09/18", "18.09.2024", "20240918"])
def test_scrub_numeric_dates(calendar_date: str) -> None:
    statement = f"The decision was on {calendar_date}. The rate was 4.25%."
    with pytest.raises(LeakageViolationError, match="calendar date"):
        validate_anonymized_prompt(statement)
    clean = scrub_text(statement)
    assert calendar_date not in clean
    assert "4.25%" in clean


def test_strip_voting_paragraphs_and_keep_guidance() -> None:
    original = "Rates may rise if needed.\n\nVoting (by notation) for the action were Name One and Name Two."
    assert scrub_text(original) == "Rates might rise if needed."


@pytest.mark.parametrize("rate", ["0 to 1/4 percent", "1-3/4 to 2 percent", "1/4 to 1/2 percent"])
def test_scrub_date_range_preserves_fractional_policy_rates(rate: str) -> None:
    clean = scrub_text(f"On March 15–16, 2020, the Committee kept the 09/18 range at {rate}.")
    assert "15–16" not in clean
    assert "09/18" not in clean
    assert rate in clean
    validate_anonymized_prompt(clean)


def _assert_no_calendar_identifiers(prompt: str) -> None:
    assert not re.search(r"(?<!\d)(?:199\d|20[0-2]\d)(?!\d)", prompt)
    assert not re.search(rf"\b(?:{'|'.join(_MONTHS)})\b", prompt, re.IGNORECASE)
    assert not re.search(rf"\b(?:{'|'.join(_CHAIRS)})\b", prompt, re.IGNORECASE)


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_prompt_includes_only_pre_decision_information(packet: FomcMeetingPacket, version: str) -> None:
    prompt = build_anonymized_prompt(packet, version)
    _assert_no_calendar_identifiers(prompt)
    assert "Meeting M-042" in prompt
    assert "t-1d" in prompt and "t-49d" in prompt
    assert "conditions improved" in prompt
    for private in ("Testmember", "John Example", "Secret label instructions", "https://", "17 de"):
        assert private not in prompt
    assert ("3m delta" in prompt and "6m delta" in prompt) == (version == "v2")
    assert ("inverted" in prompt) == (version == "v2")

    different_truth = replace(packet.ground_truth, target_upper=50, target_lower=49, delta_bps=5000)
    assert build_anonymized_prompt(replace(packet, ground_truth=different_truth), version) == prompt


def test_prompt_rejects_unknown_version(packet: FomcMeetingPacket) -> None:
    with pytest.raises(ValueError, match="prompt version"):
        build_anonymized_prompt(packet, "v3")
