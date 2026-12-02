from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from datetime import date
from pathlib import Path, PurePosixPath
from typing import TypeVar
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup, Tag

from fed_pred.domain.exceptions import DataFetchError
from fed_pred.domain.models import StatementRef

from ._http import fetch_cached

_FED = "https://www.federalreserve.gov"
_MONETARY_POLICY = f"{_FED}/monetarypolicy"
_STATEMENT_LINK = re.compile(r"monetary([0-9]{8})a\.htm", re.IGNORECASE)
_T = TypeVar("_T")


def _historical_anchors(html: str) -> Iterator[Tag]:
    for panel in BeautifulSoup(html, "html.parser").select(".panel"):
        heading = panel.select_one(".panel-heading")
        title = heading.get_text(" ", strip=True).casefold() if heading else ""
        if "meeting" not in title or "notation vote" in title:
            continue
        for link in panel.select("a[href]"):
            label = link.get_text(" ", strip=True).casefold()
            if label.startswith("statement") and "longer-run goals" not in label and "press release" not in label:
                yield link


def _calendar_anchors(html: str) -> Iterator[Tag]:
    for meeting in BeautifulSoup(html, "html.parser").select("div.fomc-meeting"):
        if "notation vote" in meeting.get_text(" ", strip=True).casefold():
            continue
        for link in meeting.select("a[href]"):
            if link.get_text(strip=True) != "HTML":
                continue
            for parent in link.parents:
                if parent is meeting:
                    break
                label, colon, _ = parent.get_text(" ", strip=True).partition(":")
                if colon and label.strip().casefold() == "statement":
                    yield link
                    break


def _statement_links(anchors: Iterable[Tag], first_year: int, last_year: int) -> dict[date, str]:
    links = {}
    for link in anchors:
        target = urlsplit(urljoin(_FED, str(link["href"])))
        match = _STATEMENT_LINK.fullmatch(PurePosixPath(target.path).name)
        if not match or target.netloc.lower() not in {"www.federalreserve.gov", "federalreserve.gov"}:
            continue
        try:
            decision_date = date.fromisoformat(match[1])
        except ValueError as error:
            raise DataFetchError(f"Invalid date in FOMC statement link: {target.path}") from error
        if first_year <= decision_date.year <= last_year:
            links.setdefault(decision_date, f"{_FED}{target.path}")
    missing_years = set(range(first_year, last_year + 1)) - {day.year for day in links}
    if missing_years:
        raise DataFetchError(f"No FOMC statement links for {', '.join(map(str, sorted(missing_years)))}")
    return links


def _statement_text(html: str) -> str:
    paragraphs = (
        " ".join(element.get_text().split())
        for element in BeautifulSoup(html, "html.parser").select("#article p")
    )
    text = "\n\n".join(
        paragraph for paragraph in paragraphs
        if paragraph and not paragraph.lower().startswith((
            "for immediate release", "for release at", "for media inquiries", "last update:",
        ))
    )
    if not text:
        raise DataFetchError("FOMC statement has no paragraphs under #article")
    return text


class FedScraper:
    def __init__(self, client: httpx.Client, cache_dir: Path) -> None:
        self.client = client
        self.cache_dir = cache_dir

    def _cached_html(self, url: str, parse: Callable[[str], _T]) -> _T:
        path = self.cache_dir / PurePosixPath(urlsplit(url).path).name
        return fetch_cached(self.client, path, url, parse)

    def _historical_links(self, year: int) -> dict[date, str]:
        return self._cached_html(
            f"{_MONETARY_POLICY}/fomchistorical{year}.htm",
            lambda html: _statement_links(_historical_anchors(html), year, year),
        )

    def list_statements(self) -> list[StatementRef]:
        # The last statement of the preceding year supplies the first meeting's briefing.
        preceding = self._historical_links(2014)
        boundary = max(preceding)
        links = {boundary: preceding[boundary]}
        for year in range(2015, 2021):
            links.update(self._historical_links(year))
        links.update(self._cached_html(
            f"{_MONETARY_POLICY}/fomccalendars.htm",
            lambda html: _statement_links(_calendar_anchors(html), 2021, 2025),
        ))
        return [
            StatementRef(day, url, self._cached_html(url, _statement_text))
            for day, url in sorted(links.items())
        ]
