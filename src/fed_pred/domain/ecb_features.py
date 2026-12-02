from __future__ import annotations

from collections.abc import Mapping, Sequence

from .features import _difference, _growth, _macro_level
from .models import MacroVintagePoint, MarketObservation

HICP_INDEX = "CP0000EZ19M086NEST"
CORE_HICP_INDEX = "00XEFDEZ19M086NEST"
HICP_YOY_OECD = "CPHPTT01EZM659N"
UNEMPLOYMENT = "LRHUTTTTEZM156S"
REAL_GDP = "CLVMNACSCAB1GQEA19"
INTERBANK_3M = "IR3TIB01EZM156N"
YIELD_10Y = "IRLTLT01EZM156N"
USD_PER_EUR = "DEXUSEU"
DEPOSIT_FACILITY_RATE = "ECBDFR"

ECB_MACRO_SERIES = (HICP_INDEX, CORE_HICP_INDEX, HICP_YOY_OECD, UNEMPLOYMENT, REAL_GDP)
ECB_MARKET_SERIES = (INTERBANK_3M, YIELD_10Y, USD_PER_EUR)
ECB_TARGET_SERIES = (DEPOSIT_FACILITY_RATE,)

MacroHistory = Mapping[str, Sequence[MacroVintagePoint]]


def _yoy(series: MacroHistory, series_id: str) -> float | None:
    history = series.get(series_id, ())
    return _growth(_macro_level(history, 0), _macro_level(history, 12))


def hicp_source(series: MacroHistory) -> str:
    """Name the series behind `hicp_yoy` so the audit trail shows when the fallback was used."""
    if _yoy(series, HICP_INDEX) is not None:
        return f"{HICP_INDEX} (index, year-on-year computed within the vintage)"
    if series.get(HICP_YOY_OECD):
        return f"{HICP_YOY_OECD} (published year-on-year rate)"
    return "unavailable"


def ecb_audit(series: MacroHistory) -> dict[str, str]:
    return {"hicp_source": hicp_source(series)}


def derive_ecb_features(
    macro: MacroHistory, market: Mapping[str, MarketObservation], target_mid: float,
) -> dict[str, float | None]:
    """Derive euro-area features; every input may be missing because ALFRED coverage has gaps."""
    def level(series_id: str) -> float | None:
        point = market.get(series_id)
        return point.value if point is not None else None

    def macro_level(series_id: str, lag: int = 0) -> float | None:
        return _macro_level(macro.get(series_id, ()), lag)

    hicp = _yoy(macro, HICP_INDEX)
    if hicp is None:
        hicp = macro_level(HICP_YOY_OECD)
    interbank = level(INTERBANK_3M)
    return {
        "hicp_yoy": hicp,
        "core_hicp_yoy": _yoy(macro, CORE_HICP_INDEX),
        "unrate_level": macro_level(UNEMPLOYMENT),
        "unrate_3m_chg": _difference(macro_level(UNEMPLOYMENT), macro_level(UNEMPLOYMENT, 3)),
        "gdp_qoq_ann": _growth(macro_level(REAL_GDP), macro_level(REAL_GDP, 3), 4),
        "euribor_3m": interbank,
        "yield_10y": level(YIELD_10Y),
        "eurusd": level(USD_PER_EUR),
        "target_mid": target_mid,
        "spread_3m_target_mid": _difference(interbank, target_mid),
        "real_rate_proxy": _difference(target_mid, hicp),
    }
