from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from types import MappingProxyType

from . import ecb_features as ecb
from .exceptions import FedPredError
from .features import MACRO_SERIES, MARKET_SERIES, TARGET_SERIES, derive_features
from .models import JsonRecord, MacroVintagePoint, MarketObservation

MacroHistory = Mapping[str, Sequence[MacroVintagePoint]]
FeatureDeriver = Callable[[MacroHistory, Mapping[str, MarketObservation], float], dict[str, float | None]]
AuditNotes = Callable[[MacroHistory], dict[str, str]]


@dataclass(frozen=True)
class FeatureSpec:
    key: str
    label: str
    group: str
    unit: str
    decimals: int
    series: tuple[str, ...]
    description: str


@dataclass(frozen=True)
class SeriesSpec:
    id: str
    label: str
    kind: str
    source: str


def _no_audit(_: MacroHistory) -> dict[str, str]:
    return {}


@dataclass(frozen=True)
class BankProfile:
    """Everything that differs between central banks, so use cases stay bank-agnostic.

    `required_series` must have observations at every cutoff. Any other series may be
    missing or stale at a cutoff and is then excluded rather than replaced by later data.
    """
    code: str
    name: str
    body: str
    region: str
    rate_label: str
    rate_kind: str
    macro_series: tuple[str, ...]
    market_series: tuple[str, ...]
    target_series: tuple[str, ...]
    required_series: frozenset[str]
    # Series that legitimately have no ALFRED vintage at some cutoffs.
    sparse_series: frozenset[str]
    derive: FeatureDeriver
    features: tuple[FeatureSpec, ...]
    series: tuple[SeriesSpec, ...]
    data_notes: tuple[str, ...] = ()
    audit_notes: AuditNotes = _no_audit
    # Days after the decision in which the policy rate takes effect. None keeps next-day labelling.
    label_window_days: int | None = None
    # Oldest acceptable latest observation, in days before the cutoff. Empty disables the check.
    max_obs_age_days: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "max_obs_age_days", MappingProxyType(dict(self.max_obs_age_days)))

    @property
    def vintage_series(self) -> tuple[str, ...]:
        return (*self.macro_series, *self.market_series)

    def metadata(self) -> JsonRecord:
        return {
            "code": self.code, "name": self.name, "body": self.body, "region": self.region,
            "rate_label": self.rate_label, "rate_kind": self.rate_kind,
            "data_notes": list(self.data_notes),
            "features": [{**asdict(spec), "series": list(spec.series)} for spec in self.features],
            "series": [asdict(spec) for spec in self.series],
        }


def _feature(
    key: str, label: str, group: str, unit: str, decimals: int, series: Sequence[str], description: str,
) -> FeatureSpec:
    return FeatureSpec(key, label, group, unit, decimals, tuple(series), description)


_FED_FEATURES = (
    _feature("headline_cpi_yoy", "Headline CPI inflation", "inflation", "%", 2, ["CPIAUCSL"],
             "Year-on-year change in the consumer price index."),
    _feature("core_cpi_yoy", "Core CPI inflation", "inflation", "%", 2, ["CPILFESL"],
             "Year-on-year CPI change excluding food and energy."),
    _feature("core_pce_yoy", "Core PCE inflation", "inflation", "%", 2, ["PCEPILFE"],
             "Year-on-year change in the Fed's preferred inflation gauge."),
    _feature("core_pce_3m_ann", "Core PCE, 3-month annualized", "inflation", "%", 2, ["PCEPILFE"],
             "Recent core PCE momentum, annualized."),
    _feature("unrate_level", "Unemployment rate", "labour", "%", 1, ["UNRATE"],
             "Latest published unemployment rate."),
    _feature("unrate_3m_chg", "Unemployment, 3-month change", "labour", "pp", 1, ["UNRATE"],
             "Change in the unemployment rate over three months."),
    _feature("payems_3m_avg", "Payroll growth, 3-month average", "labour", "k", 0, ["PAYEMS"],
             "Average monthly change in nonfarm payrolls, in thousands of jobs."),
    _feature("gdp_qoq_ann", "Real GDP growth", "growth", "%", 1, ["GDPC1"],
             "Quarter-on-quarter real GDP growth, annualized."),
    _feature("effr_level", "Effective federal funds rate", "financial", "%", 2, ["EFFR", "DFF"],
             "Overnight rate actually traded, the day before the cutoff."),
    _feature("dgs2", "2-year Treasury yield", "financial", "%", 2, ["DGS2"],
             "Market-implied path of policy over two years."),
    _feature("dgs10", "10-year Treasury yield", "financial", "%", 2, ["DGS10"],
             "Long-term benchmark yield."),
    _feature("t10y2y", "Yield curve (10Y minus 2Y)", "financial", "pp", 2, ["T10Y2Y", "DGS10", "DGS2"],
             "Slope of the Treasury curve; negative means inverted."),
    _feature("vix", "VIX volatility index", "financial", "index", 1, ["VIXCLS"],
             "Equity-market implied volatility."),
    _feature("baa10y", "Credit spread (Baa minus 10Y)", "financial", "pp", 2, ["BAA10Y"],
             "Corporate credit risk premium."),
    _feature("target_mid", "Target range midpoint", "policy", "%", 3, ["DFEDTARU", "DFEDTARL"],
             "Midpoint of the target range in force before the meeting."),
    _feature("spread_2y_target_mid", "2-year yield minus target", "policy", "pp", 2, ["DGS2"],
             "Positive values mean markets price hikes; negative values price cuts."),
    _feature("real_rate_proxy", "Real policy rate", "policy", "%", 2, ["EFFR", "PCEPILFE"],
             "Effective rate minus core PCE inflation."),
)

_FED_SERIES = (
    SeriesSpec("CPIAUCSL", "Consumer price index, all items", "macro", "ALFRED"),
    SeriesSpec("CPILFESL", "Consumer price index, core", "macro", "ALFRED"),
    SeriesSpec("PCEPILFE", "Core PCE price index", "macro", "ALFRED"),
    SeriesSpec("UNRATE", "Unemployment rate", "macro", "ALFRED"),
    SeriesSpec("PAYEMS", "Nonfarm payrolls", "macro", "ALFRED"),
    SeriesSpec("GDPC1", "Real gross domestic product", "macro", "ALFRED"),
    SeriesSpec("EFFR", "Effective federal funds rate", "market", "ALFRED"),
    SeriesSpec("DFF", "Federal funds effective rate (daily)", "market", "ALFRED"),
    SeriesSpec("DGS2", "2-year Treasury yield", "market", "ALFRED"),
    SeriesSpec("DGS10", "10-year Treasury yield", "market", "ALFRED"),
    SeriesSpec("T10Y2Y", "10-year minus 2-year Treasury spread", "market", "ALFRED"),
    SeriesSpec("VIXCLS", "CBOE volatility index", "market", "ALFRED"),
    SeriesSpec("BAA10Y", "Baa corporate minus 10-year Treasury spread", "market", "ALFRED"),
    SeriesSpec("DFEDTARU", "Federal funds target range, upper limit", "target", "FRED"),
    SeriesSpec("DFEDTARL", "Federal funds target range, lower limit", "target", "FRED"),
)

FED = BankProfile(
    code="fed", name="Federal Reserve", body="FOMC", region="United States",
    rate_label="Federal funds target range", rate_kind="range",
    macro_series=MACRO_SERIES, market_series=MARKET_SERIES, target_series=TARGET_SERIES,
    required_series=frozenset(MACRO_SERIES), sparse_series=frozenset(), derive=derive_features,
    features=_FED_FEATURES, series=_FED_SERIES,
    data_notes=(
        "Every macro and market series is the ALFRED vintage dated one day before the decision.",
        "EFFR vintages start in March 2016; the daily DFF series stands in before that.",
    ),
)

_ECB_FEATURES = (
    _feature("hicp_yoy", "HICP inflation", "inflation", "%", 2, [ecb.HICP_INDEX, ecb.HICP_YOY_OECD],
             "Year-on-year change in euro-area consumer prices."),
    _feature("core_hicp_yoy", "Core HICP inflation", "inflation", "%", 2, [ecb.CORE_HICP_INDEX],
             "Year-on-year HICP change excluding energy, food, alcohol and tobacco."),
    _feature("unrate_level", "Unemployment rate", "labour", "%", 1, [ecb.UNEMPLOYMENT],
             "Latest published euro-area unemployment rate."),
    _feature("unrate_3m_chg", "Unemployment, 3-month change", "labour", "pp", 1, [ecb.UNEMPLOYMENT],
             "Change in the unemployment rate over three months."),
    _feature("gdp_qoq_ann", "Real GDP growth", "growth", "%", 1, [ecb.REAL_GDP],
             "Quarter-on-quarter euro-area real GDP growth, annualized."),
    _feature("euribor_3m", "3-month interbank rate", "financial", "%", 2, [ecb.INTERBANK_3M],
             "Monthly average three-month interbank rate."),
    _feature("yield_10y", "10-year government bond yield", "financial", "%", 2, [ecb.YIELD_10Y],
             "Monthly average euro-area long-term yield."),
    _feature("eurusd", "EUR/USD exchange rate", "financial", "level", 4, [ecb.USD_PER_EUR],
             "US dollars per euro, latest daily fixing."),
    _feature("target_mid", "Deposit facility rate", "policy", "%", 2, [ecb.DEPOSIT_FACILITY_RATE],
             "Deposit facility rate in force before the meeting."),
    _feature("spread_3m_target_mid", "3-month rate minus deposit rate", "policy", "pp", 2, [ecb.INTERBANK_3M],
             "Positive values mean money markets sit above the policy rate."),
    _feature("real_rate_proxy", "Real policy rate", "policy", "%", 2, [ecb.DEPOSIT_FACILITY_RATE, ecb.HICP_INDEX],
             "Deposit facility rate minus HICP inflation."),
)

_ECB_SERIES = (
    SeriesSpec(ecb.HICP_INDEX, "HICP, all items (index)", "macro", "ALFRED"),
    SeriesSpec(ecb.CORE_HICP_INDEX, "HICP excluding energy, food, alcohol and tobacco (index)", "macro", "ALFRED"),
    SeriesSpec(ecb.HICP_YOY_OECD, "HICP, year-on-year rate (OECD)", "macro", "ALFRED"),
    SeriesSpec(ecb.UNEMPLOYMENT, "Harmonised unemployment rate (OECD)", "macro", "ALFRED"),
    SeriesSpec(ecb.REAL_GDP, "Real gross domestic product, euro area", "macro", "ALFRED"),
    SeriesSpec(ecb.INTERBANK_3M, "3-month interbank rate (OECD)", "market", "ALFRED"),
    SeriesSpec(ecb.YIELD_10Y, "10-year government bond yield (OECD)", "market", "ALFRED"),
    SeriesSpec(ecb.USD_PER_EUR, "US dollars per euro", "market", "ALFRED"),
    SeriesSpec(ecb.DEPOSIT_FACILITY_RATE, "ECB deposit facility rate", "target", "FRED"),
)

_MONTHLY_MAX_AGE = 120
_QUARTERLY_MAX_AGE = 240

ECB = BankProfile(
    code="ecb", name="European Central Bank", body="Governing Council", region="Euro area",
    rate_label="Deposit facility rate", rate_kind="single",
    macro_series=ecb.ECB_MACRO_SERIES, market_series=ecb.ECB_MARKET_SERIES,
    target_series=ecb.ECB_TARGET_SERIES, required_series=frozenset(),
    sparse_series=frozenset((*ecb.ECB_MACRO_SERIES, *ecb.ECB_MARKET_SERIES)),
    derive=ecb.derive_ecb_features, features=_ECB_FEATURES, series=_ECB_SERIES,
    data_notes=(
        "Euro-area series come from ALFRED vintages dated one day before the decision; "
        "a series with no vintage at that date is left empty, never backfilled with revised data.",
        "A series whose latest observation is older than about four months (eight for GDP) "
        "at the cutoff is treated as unavailable.",
        "Unemployment, the 3-month interbank rate and the 10-year yield are only fresh in "
        "ALFRED for part of the sample, so those indicators have gaps.",
        "The 3-month rate and 10-year yield are monthly averages, not daily quotes.",
        "The decision label is the deposit facility rate, which takes effect several days after the meeting.",
        "No language-model predictions have been run for the ECB; only rule-based baselines are available.",
    ),
    audit_notes=ecb.ecb_audit, label_window_days=10,
    max_obs_age_days={
        **dict.fromkeys((*ecb.ECB_MACRO_SERIES, *ecb.ECB_MARKET_SERIES), _MONTHLY_MAX_AGE),
        ecb.REAL_GDP: _QUARTERLY_MAX_AGE,
    },
)

BANKS: Mapping[str, BankProfile] = MappingProxyType({FED.code: FED, ECB.code: ECB})


def get_bank(code: str) -> BankProfile:
    try:
        return BANKS[code]
    except KeyError:
        raise FedPredError(f"Unknown central bank: {code}") from None
