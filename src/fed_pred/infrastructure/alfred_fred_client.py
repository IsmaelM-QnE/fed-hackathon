from __future__ import annotations

import csv
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from io import StringIO
from math import isfinite
from pathlib import Path
from threading import local

import httpx

from fed_pred.domain.exceptions import DataFetchError
from fed_pred.domain.features import MACRO_SERIES, MARKET_SERIES, TARGET_SERIES
from fed_pred.domain.leakage_guard import assert_no_future_dates
from fed_pred.domain.models import MacroVintagePoint, MarketObservation

from ._http import fetch_cached

_ALFRED = "https://alfred.stlouisfed.org/graph/alfredgraph.csv"
_FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv"


def _observations(content: str, series_id: str, vintage_date: date | None) -> list[tuple[date, float]]:
    rows = csv.reader(StringIO(content.lstrip("\ufeff")))
    header = [column.strip() for column in next(rows, [])]
    value_headers = {series_id}
    if vintage_date is not None:
        # A vintage-specific header guards against accidental undated or current data.
        iso_date = vintage_date.isoformat()
        value_headers = {f"{series_id}_{iso_date}", f"{series_id}_{iso_date.replace('-', '')}"}
    if len(header) != 2 or header[0].lower() not in {"date", "observation_date"} or header[1] not in value_headers:
        raise DataFetchError(f"Unexpected CSV header for {series_id} ({vintage_date or 'daily'})")

    data = {}
    for row in rows:
        if not row:
            continue
        try:
            observed, raw = (column.strip() for column in row)
            if raw in {"", ".", "NA"}:
                continue
            value = float(raw)
            day = date.fromisoformat(observed)
            if not isfinite(value) or day in data:
                raise ValueError("Non-finite or duplicate observation")
        except ValueError as error:
            raise DataFetchError(f"Invalid CSV observation for {series_id} at row {rows.line_num}") from error
        data[day] = value
    if not data:
        raise DataFetchError(f"No numeric observations for {series_id}")
    return sorted(data.items())


class AlfredFredClient:
    def __init__(
        self, client: httpx.Client, alfred_cache: Path, fred_cache: Path,
        vintage_series: Sequence[str] = (*MACRO_SERIES, *MARKET_SERIES),
        target_series: Sequence[str] = TARGET_SERIES,
        optional_series: Sequence[str] = (),
    ) -> None:
        self.client = client
        self.alfred_cache = alfred_cache
        self.fred_cache = fred_cache
        self.vintage_series = frozenset(vintage_series)
        self.target_series = frozenset(target_series)
        # ALFRED answers 404 when a series has no vintage yet; only these may be absent.
        self.optional_series = frozenset(optional_series)
        self._thread_local = local()

    def _fetch_vintage_with(self, client: httpx.Client, series_id: str, vintage_date: date) -> list[MacroVintagePoint]:
        if series_id not in self.vintage_series:
            raise DataFetchError(f"Unsupported ALFRED series: {series_id}")
        # EFFR's ALFRED archive starts in March 2016. Use vintaged DFF before then.
        if series_id == "EFFR" and vintage_date < date(2016, 3, 1):
            return []

        optional = series_id in self.optional_series

        def parse(content: str) -> list[MacroVintagePoint]:
            if optional and not content.strip():
                return []
            observations = _observations(content, series_id, vintage_date)
            assert_no_future_dates(vintage_date, (day for day, _ in observations))
            return [MacroVintagePoint(series_id, day, vintage_date, value) for day, value in observations]

        return fetch_cached(
            client, self.alfred_cache / f"{series_id}_{vintage_date}.csv", _ALFRED,
            parse, {"id": series_id, "vintage_date": vintage_date.isoformat()}, missing_ok=optional,
        )

    def fetch_vintage(self, series_id: str, vintage_date: date) -> list[MacroVintagePoint]:
        return self._fetch_vintage_with(self.client, series_id, vintage_date)

    def prefetch_vintages(
        self, series_ids: Sequence[str], vintage_dates: Sequence[date], max_workers: int = 6,
    ) -> None:
        """Warm the local ALFRED disk cache concurrently before deterministic packet assembly."""
        jobs = [
            (series_id, cutoff)
            for cutoff in vintage_dates
            for series_id in series_ids
            if not (series_id == "EFFR" and cutoff < date(2016, 3, 1))
            and not (self.alfred_cache / f"{series_id}_{cutoff}.csv").exists()
        ]
        if not jobs:
            return
        clients: list[httpx.Client] = []

        def worker(job: tuple[str, date]) -> None:
            thread_client = getattr(self._thread_local, "client", None)
            if thread_client is None:
                candidate = httpx.Client(timeout=30, follow_redirects=True)
                if candidate is self.client:
                    thread_client = self.client
                else:
                    thread_client = candidate
                    clients.append(thread_client)
                self._thread_local.client = thread_client
            self._fetch_vintage_with(thread_client, job[0], job[1])

        try:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                for _ in pool.map(worker, jobs):
                    pass
        finally:
            for thread_client in clients:
                thread_client.close()

    def fetch_daily(self, series_id: str) -> list[MarketObservation]:
        if series_id not in self.target_series:
            raise DataFetchError(f"Unsupported FRED series: {series_id}")

        def parse(content: str) -> list[MarketObservation]:
            return [MarketObservation(series_id, day, value)
                    for day, value in _observations(content, series_id, None)]

        return fetch_cached(self.client, self.fred_cache / f"{series_id}.csv", _FRED, parse, {"id": series_id})
