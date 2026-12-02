from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from .features import MACRO_SERIES, MARKET_SERIES, macro_features
from .leakage_guard import (
    CHAIR_RE, MONTH_PATTERN, MONTH_RE, NUMERIC_DATE_OR_RATE_RE, YEAR_RE,
    validate_anonymized_prompt, validate_packet_no_leakage,
)
from .models import FomcMeetingPacket, MacroVintagePoint, MarketObservation

_VOTING_RE = re.compile(r"\bVoting\s+(?:\([^)]*\)\s+)?(?:for|against|in favor of)\b", re.IGNORECASE)
_CALENDAR_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_CALENDAR_DAY_RANGE = rf"{_CALENDAR_DAY}(?:\s*[-‐‑–—]\s*{_CALENDAR_DAY})?"
_MONTH_DAY_RE = re.compile(
    rf"\b(?:(?:{MONTH_PATTERN})\.?\s+{_CALENDAR_DAY_RANGE}"
    rf"|{_CALENDAR_DAY_RANGE}\s+(?:de\s+)?(?:{MONTH_PATTERN}))"
    r"(?:,?\s+(?:de\s+)?\d{4})?\b",
    re.IGNORECASE,
)
_FEATURE_UNITS = {
    "headline_cpi_yoy": "%", "core_cpi_yoy": "%", "core_pce_yoy": "%",
    "core_pce_3m_ann": "%", "unrate_level": "%", "unrate_3m_chg": "pp",
    "payems_3m_avg": "thousand jobs per month", "gdp_qoq_ann": "%",
    "effr_level": "%", "dgs2": "%", "dgs10": "%", "t10y2y": "pp",
    "vix": "index points", "baa10y": "pp", "target_mid": "%",
    "spread_2y_target_mid": "pp", "real_rate_proxy": "pp",
}


def scrub_text(text: str) -> str:
    """Drop the voter roster and remove calendar markers from the remaining statement."""
    text = _VOTING_RE.split(text, maxsplit=1)[0]
    text = NUMERIC_DATE_OR_RATE_RE.sub(lambda match: match.group() if match["rate"] is not None else " ", text)
    for pattern in (_MONTH_DAY_RE, YEAR_RE, CHAIR_RE):
        text = pattern.sub(" ", text)
    text = MONTH_RE.sub(lambda match: "might" if match.group() == "may" else " ", text)
    paragraphs = (" ".join(part.split()) for part in re.split(r"\n\s*\n", text))
    return "\n\n".join(part for part in paragraphs if part)


def _offset(decision_date: date, earlier: date) -> str:
    return f"t-{(decision_date - earlier).days}d"


def _number(value: float | None) -> str:
    if value is None:
        return "unavailable"
    number = f"{value:.4f}".rstrip("0").rstrip(".")
    return f"{value:.3e}" if YEAR_RE.search(number) else number


def _format_snapshot(packet: FomcMeetingPacket) -> list[str]:
    return [
        f"- {name} ({unit}): {_number(packet.derived_features.get(name))}"
        for name, unit in _FEATURE_UNITS.items()
    ]


def _latest_input_dates(packet: FomcMeetingPacket) -> str:
    latest: dict[str, date] = {}
    points: tuple[MacroVintagePoint | MarketObservation, ...] = (*packet.macro_vintages, *packet.market_series)
    for point in points:
        latest[point.series_id] = max(latest.get(point.series_id, point.obs_date), point.obs_date)
    return ", ".join(
        f"{series_id} {_offset(packet.decision_date, latest[series_id])}"
        for series_id in (*MACRO_SERIES, *MARKET_SERIES) if series_id in latest
    ) or "unavailable"


def _momentum(packet: FomcMeetingPacket) -> list[str]:
    macro: dict[str, list[MacroVintagePoint]] = defaultdict(list)
    for point in packet.macro_vintages:
        macro[point.series_id].append(point)
    lines = ["Macro momentum (change since the indicated relative period):"]
    recent = macro_features(macro)
    lag_3m, lag_6m = (macro_features(macro, months) for months in (3, 6))
    for feature in ("headline_cpi_yoy", "core_cpi_yoy", "core_pce_yoy", "unrate_level", "payems_3m_avg"):
        current = recent[feature]
        changes = [
            _number(current - lag if current is not None and lag is not None else None)
            for lag in (lag_3m[feature], lag_6m[feature])
        ]
        unit = "thousand jobs per month" if feature == "payems_3m_avg" else "pp"
        lines.append(f"- {feature} ({unit}): 3m delta {changes[0]}, 6m delta {changes[1]}")

    slope = packet.derived_features.get("t10y2y")
    if slope is None:
        regime = "unavailable"
    elif slope < 0:
        regime = "inverted"
    elif slope > 0:
        regime = "upward sloping"
    else:
        regime = "flat"
    real_rate = packet.derived_features.get("real_rate_proxy")
    lines.extend([
        f"Yield curve regime (10y minus 2y): {regime}.",
        f"Real policy rate proxy (effective rate less core PCE inflation, pp): {_number(real_rate)}.",
        "Read the previous statement for its policy stance and conditional forward guidance. "
        "Weigh that stance against changes in inflation, labor conditions, and financial conditions.",
    ])
    return lines


def build_anonymized_prompt(packet: FomcMeetingPacket, prompt_version: str = "v1") -> str:
    validate_packet_no_leakage(packet)
    if prompt_version not in {"v1", "v2"}:
        raise ValueError(f"Unknown prompt version: {prompt_version}")
    if not re.fullmatch(r"M-[0-9]{3}", packet.meeting_id):
        raise ValueError("Anonymized meeting IDs must have the form M-042")

    lines = [
        f"Meeting {packet.meeting_id}",
        f"Information cutoff: {_offset(packet.decision_date, packet.cutoff_date)}.",
        "Predict the change in the federal funds target midpoint at this FOMC decision.",
        "Point-in-time macro and market snapshot (pp = percentage points):",
        *_format_snapshot(packet),
        f"Latest input observation offsets: {_latest_input_dates(packet)}.",
    ]
    if prompt_version == "v2":
        lines.extend(_momentum(packet))
    if packet.prev_statement:
        age = _offset(packet.decision_date, packet.prev_statement.meeting_date)
        lines.extend([f"Previous statement ({age}):", scrub_text(packet.prev_statement.text)])
    else:
        lines.append("Previous statement: unavailable.")
    lines.append(
        "Return a JSON object with direction (cut, hold, or hike), delta_bps "
        "(-100, -75, -50, -25, 0, 25, 50, or 75), confidence (0 to 1), "
        "key_drivers (1 to 5 short strings), and reasoning."
    )
    prompt = "\n".join(lines)
    validate_anonymized_prompt(prompt)
    return prompt
