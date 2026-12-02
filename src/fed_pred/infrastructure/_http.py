from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from time import sleep
from typing import TypeVar

import httpx

from fed_pred.domain.exceptions import DataFetchError

from .storage import atomic_write_text

_BACKOFF_SECONDS = (1, 2, 4)
_T = TypeVar("_T")


def fetch_text(client: httpx.Client, url: str, params: dict[str, str] | None = None) -> str:
    for delay in (*_BACKOFF_SECONDS, None):
        try:
            response = client.get(url, params=params)
            response.raise_for_status()
            return response.text
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            if delay is None or (status not in (404, 408, 429) and not 500 <= status < 600):
                raise DataFetchError(f"HTTP {status} fetching {error.request.url}") from error
        except httpx.RequestError as error:
            if delay is None:
                raise DataFetchError(f"Unable to fetch {error.request.url}: {error}") from error
        if delay is not None:
            sleep(delay)
    raise AssertionError("HTTP retry loop must return or raise")


def fetch_cached(
    client: httpx.Client, path: Path, url: str, parse: Callable[[str], _T],
    params: dict[str, str] | None = None,
) -> _T:
    try:
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        content = fetch_text(client, url, params)
        result = parse(content)
        atomic_write_text(path, content)
        return result
    return parse(content)
