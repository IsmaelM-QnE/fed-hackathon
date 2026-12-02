from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date

from .models import MacroVintagePoint, MarketObservation

MACRO_SERIES = ("CPIAUCSL", "CPILFESL", "PCEPILFE", "UNRATE", "PAYEMS", "GDPC1")
MARKET_SERIES = ("EFFR", "DFF", "DGS2", "DGS10", "T10Y2Y", "VIXCLS", "BAA10Y")
TARGET_SERIES = ("DFEDTARU", "DFEDTARL")


def _difference(current: float | None, previous: float | None) -> float | None:
    if current is None or previous is None:
        return None
    return current - previous


def _growth(current: float | None, previous: float | None, periods: int = 1) -> float | None:
    if current is None or previous is None or previous <= 0:
        return None
    return ((current / previous) ** periods - 1) * 100


def _month_index(day: date) -> int:
    return day.year * 12 + day.month


def _macro_level(history: Sequence[MacroVintagePoint], months_back: int) -> float | None:
    if not history:
        return None
    period = _month_index(max(point.obs_date for point in history)) - months_back
    return next((point.value for point in history if _month_index(point.obs_date) == period), None)


def macro_features(
    series: Mapping[str, Sequence[MacroVintagePoint]], months_back: int = 0,
) -> dict[str, float | None]:
    """Use calendar lags within one vintage so missing periods cannot shift a comparison."""
    def level(series_id: str, lag: int = 0) -> float | None:
        return _macro_level(series.get(series_id, ()), months_back + lag)

    payroll_change = _difference(level("PAYEMS"), level("PAYEMS", 3))
    return {
        "headline_cpi_yoy": _growth(level("CPIAUCSL"), level("CPIAUCSL", 12)),
        "core_cpi_yoy": _growth(level("CPILFESL"), level("CPILFESL", 12)),
        "core_pce_yoy": _growth(level("PCEPILFE"), level("PCEPILFE", 12)),
        "core_pce_3m_ann": _growth(level("PCEPILFE"), level("PCEPILFE", 3), 4),
        "unrate_level": level("UNRATE"),
        "unrate_3m_chg": _difference(level("UNRATE"), level("UNRATE", 3)),
        "payems_3m_avg": payroll_change / 3 if payroll_change is not None else None,
        "gdp_qoq_ann": _growth(level("GDPC1"), level("GDPC1", 3), 4),
    }


def derive_features(
    macro: Mapping[str, Sequence[MacroVintagePoint]],
    market: Mapping[str, MarketObservation],
    target_mid: float,
) -> dict[str, float | None]:
    def level(series_id: str) -> float | None:
        point = market.get(series_id)
        return point.value if point is not None else None

    features = macro_features(macro)
    effr = level("EFFR")
    if effr is None:
        effr = level("DFF")
    dgs2, dgs10 = level("DGS2"), level("DGS10")
    curve = level("T10Y2Y")
    return {
        **features,
        "effr_level": effr,
        "dgs2": dgs2,
        "dgs10": dgs10,
        "t10y2y": curve if curve is not None else _difference(dgs10, dgs2),
        "vix": level("VIXCLS"),
        "baa10y": level("BAA10Y"),
        "target_mid": target_mid,
        "spread_2y_target_mid": _difference(dgs2, target_mid),
        "real_rate_proxy": _difference(effr, features["core_pce_yoy"]),
    }
