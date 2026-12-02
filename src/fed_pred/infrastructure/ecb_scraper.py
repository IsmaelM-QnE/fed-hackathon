from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from pathlib import Path, PurePosixPath
from typing import TypeVar
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from fed_pred.domain.exceptions import DataFetchError
from fed_pred.domain.models import StatementRef

from ._http import fetch_cached

_ECB = "https://www.ecb.europa.eu"
_INDEX = _ECB + "/press/govcdec/mopo/{year}/html/index_include.en.html"
_DECISION_TITLE = "monetary policy decisions"
_PRESS_RELEASE_PATH = re.compile(r"/press/pr/date/\d{4}/html/[^/]+\.en\.html")
_BOILERPLATE = ("reproduction is permitted", "disclaimer", "media contacts", "for media queries")
_T = TypeVar("_T")


def decision_links(html: str, year: int) -> dict[date, str]:
    """Map decision dates to the English "Monetary policy decisions" press release.

    The yearly index also lists meeting accounts, press-conference statements, PDFs and
    programme announcements; only the scheduled rate-decision release identifies a meeting.
    """
    links: dict[date, str] = {}
    for term in BeautifulSoup(html, "html.parser").find_all("dt"):
        entry = term.find_next_sibling("dd")
        anchor = entry.select_one(".title a[href]") if entry else None
        if anchor is None or " ".join(anchor.get_text().split()).casefold() != _DECISION_TITLE:
            continue
        target = urlsplit(urljoin(_ECB, str(anchor["href"])))
        if target.netloc.lower() != "www.ecb.europa.eu" or not _PRESS_RELEASE_PATH.fullmatch(target.path):
            continue
        try:
            decision_date = date.fromisoformat(str(term.get("isodate", "")))
        except ValueError as error:
            raise DataFetchError(f"Invalid date in ECB decision index for {year}") from error
        if decision_date.year == year:
            links.setdefault(decision_date, f"{_ECB}{target.path}")
    if not links:
        raise DataFetchError(f"No ECB monetary policy decisions found for {year}")
    return links


def statement_text(html: str) -> str:
    paragraphs = (
        " ".join(element.get_text().split())
        for element in BeautifulSoup(html, "html.parser").select("main .section p")
    )
    text = "\n\n".join(
        paragraph for paragraph in paragraphs
        if paragraph and paragraph.strip("* ") and not paragraph.casefold().startswith(_BOILERPLATE)
    )
    if not text:
        raise DataFetchError("ECB press release has no paragraphs under main .section")
    return text


class EcbScraper:
    def __init__(self, client: httpx.Client, cache_dir: Path, first_year: int = 2015, last_year: int = 2025) -> None:
        self.client = client
        self.cache_dir = cache_dir
        self.first_year = first_year
        self.last_year = last_year

    def _cached_html(self, url: str, name: str, parse: Callable[[str], _T]) -> _T:
        return fetch_cached(self.client, self.cache_dir / name, url, parse)

    def _links(self, year: int) -> dict[date, str]:
        return self._cached_html(
            _INDEX.format(year=year), f"index_{year}.html", lambda html: decision_links(html, year),
        )

    def list_statements(self) -> list[StatementRef]:
        # The last decision of the preceding year supplies the first meeting's briefing.
        preceding = self._links(self.first_year - 1)
        boundary = max(preceding)
        links = {boundary: preceding[boundary]}
        for year in range(self.first_year, self.last_year + 1):
            links.update(self._links(year))
        return [
            StatementRef(day, url, self._cached_html(url, PurePosixPath(urlsplit(url).path).name, statement_text))
            for day, url in sorted(links.items())
        ]
