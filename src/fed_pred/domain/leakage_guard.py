from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date

from .exceptions import LeakageViolationError
from .models import FomcMeetingPacket

MONTH_PATTERN = (
    r"january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec|"
    r"enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|"
    r"octubre|noviembre|diciembre|ene|abr|ago|dic"
)
MONTH_RE = re.compile(rf"\b(?:{MONTH_PATTERN})\b", re.IGNORECASE)
YEAR_RE = re.compile(r"(?<!\d)(?:199\d|20\d{2})(?!\d)")
CHAIR_RE = re.compile(
    r"\b(?:(?:janet|jerome|ben|alan)(?:\s+[a-z]\.)?\s+)?"
    r"(?:yellen|powell|bernanke|greenspan)\b",
    re.IGNORECASE,
)
_RATE_FRACTION = r"(?:\d+[-‐‑–—])?(?:1/2|[1-3]/4|[1-7]/8)"
_RATE_NUMBER = r"\d+(?:\.\d+)?"
# Match policy rates first so dates and fractions are distinguished the same way when scrubbing and validating.
NUMERIC_DATE_OR_RATE_RE = re.compile(
    rf"(?<![\d.])(?P<rate>{_RATE_FRACTION}(?:\s+to\s+(?:{_RATE_FRACTION}|{_RATE_NUMBER}))?"
    rf"|{_RATE_NUMBER}\s+to\s+{_RATE_FRACTION})\s*(?:%|percent(?:age)?\b)|"
    r"(?<![\d.])(?:\d{4}[-/.‐‑–—]\d{1,2}[-/.‐‑–—]\d{1,2}|"
    r"\d{1,2}[-/.‐‑–—]\d{1,2}[-/.‐‑–—](?:\d{4}|\d{2})|"
    r"\d{1,2}/\d{1,2}|"
    r"(?:19|20)\d{6})(?!\d|\.\d)",
    re.IGNORECASE,
)


def assert_no_future_dates(
    cutoff_date: date, obs_dates: Iterable[date] = (), vintage_dates: Iterable[date] = (),
) -> None:
    for label, dates in (("observation", obs_dates), ("vintage", vintage_dates)):
        for value in dates:
            if value > cutoff_date:
                raise LeakageViolationError(f"{label} date {value} exceeds cutoff {cutoff_date}")


def validate_packet_no_leakage(packet: FomcMeetingPacket) -> None:
    if packet.cutoff_date >= packet.decision_date:
        raise LeakageViolationError("Cutoff must precede the decision")
    if packet.prev_statement and packet.prev_statement.meeting_date > packet.cutoff_date:
        raise LeakageViolationError("Previous statement must be available by the cutoff")
    points = (*packet.macro_vintages, *packet.market_series)
    assert_no_future_dates(
        packet.cutoff_date,
        (point.obs_date for point in points),
        (point.vintage_date for point in points if point.vintage_date is not None),
    )
    if any(point.vintage_date != packet.cutoff_date for point in packet.market_series):
        raise LeakageViolationError("Market observations require the exact cutoff vintage. Rebuild the dataset.")


def validate_anonymized_prompt(prompt_text: str) -> None:
    if any(match["rate"] is None for match in NUMERIC_DATE_OR_RATE_RE.finditer(prompt_text)):
        raise LeakageViolationError("Anonymized prompt contains a calendar date")
    for label, pattern in (
        ("year", YEAR_RE), ("month", MONTH_RE), ("Fed Chair name", CHAIR_RE),
    ):
        if pattern.search(prompt_text):
            raise LeakageViolationError(f"Anonymized prompt contains a {label}")
