"""Multi-market analytical utilities for Forex, Crypto, and Commodities."""

from __future__ import annotations

import math
from datetime import UTC, datetime

from trademind.core.exceptions import MarketDataError
from trademind.intelligence.market_data.schemas import (
    CommodityCategory,
    ForexPairCategory,
    ForexPairMetrics,
    ProviderAttribution,
)

_MAJOR_PAIRS = frozenset(
    {"EUR/USD", "USD/JPY", "GBP/USD", "USD/CHF", "USD/CAD", "AUD/USD", "NZD/USD"}
)
_G10_CURRENCIES = frozenset({"USD", "EUR", "JPY", "GBP", "CHF", "CAD", "AUD", "NZD"})

COMMODITY_SPECS: dict[str, dict[str, str]] = {
    "GC": {"name": "Gold Futures", "category": CommodityCategory.METALS, "unit": "100 troy oz"},
    "SI": {"name": "Silver Futures", "category": CommodityCategory.METALS, "unit": "5,000 troy oz"},
    "CL": {"name": "WTI Crude Oil", "category": CommodityCategory.ENERGY, "unit": "1,000 barrels"},
    "NG": {
        "name": "Henry Hub Natural Gas",
        "category": CommodityCategory.ENERGY,
        "unit": "10,000 MMBtu",
    },
    "ZC": {
        "name": "Corn Futures",
        "category": CommodityCategory.AGRICULTURE,
        "unit": "5,000 bushels",
    },
    "ZW": {
        "name": "Wheat Futures",
        "category": CommodityCategory.AGRICULTURE,
        "unit": "5,000 bushels",
    },
    "ZS": {
        "name": "Soybean Futures",
        "category": CommodityCategory.AGRICULTURE,
        "unit": "5,000 bushels",
    },
}


def normalize_fx_pair(pair: str) -> tuple[str, str, str]:
    """Normalize 'EURUSD' or 'eur/usd' into ('EUR/USD', 'EUR', 'USD')."""
    cleaned = pair.strip().upper().replace("-", "/")
    if "/" in cleaned:
        parts = cleaned.split("/")
        if len(parts) != 2 or len(parts[0]) != 3 or len(parts[1]) != 3:
            raise MarketDataError("Invalid FX pair format.", context={"pair": pair})
        base, quote = parts
    elif len(cleaned) == 6:
        base, quote = cleaned[:3], cleaned[3:]
    else:
        raise MarketDataError("Invalid FX pair format.", context={"pair": pair})
    return f"{base}/{quote}", base, quote


def classify_forex_pair(pair: str) -> ForexPairCategory:
    """Classify an FX pair as major, minor (G10 cross), or exotic."""
    norm, base, quote = normalize_fx_pair(pair)
    if norm in _MAJOR_PAIRS:
        return ForexPairCategory.MAJOR
    if base in _G10_CURRENCIES and quote in _G10_CURRENCIES:
        return ForexPairCategory.MINOR
    return ForexPairCategory.EXOTIC


def calculate_pip_size(pair: str) -> float:
    """Return standard pip size (0.01 for JPY-quoted pairs, 0.0001 otherwise)."""
    _, _, quote = normalize_fx_pair(pair)
    return 0.01 if quote == "JPY" else 0.0001


def calculate_lot_units(lots: float, *, lot_type: str = "standard") -> float:
    """Convert lot count to currency units (standard=100k, mini=10k, micro=1k)."""
    multipliers = {"standard": 100_000.0, "mini": 10_000.0, "micro": 1_000.0}
    if lot_type not in multipliers:
        raise MarketDataError("Unsupported lot_type.", context={"lot_type": lot_type})
    if lots <= 0:
        raise MarketDataError("Lot size must be positive.", context={"lots": lots})
    return lots * multipliers[lot_type]


def calculate_pip_value_usd(pair: str, exchange_rate: float, *, lots: float = 1.0) -> float:
    """Calculate pip value in USD for USD-quoted or USD-based pairs."""
    if exchange_rate <= 0:
        raise MarketDataError("Exchange rate must be positive.", context={"rate": exchange_rate})
    _, base, quote = normalize_fx_pair(pair)
    units = calculate_lot_units(lots, lot_type="standard")
    pip_size = calculate_pip_size(pair)
    if quote == "USD":
        return round(units * pip_size, 4)
    if base == "USD":
        return round((units * pip_size) / exchange_rate, 4)
    raise MarketDataError(
        "Cross-pair pip value requires quote-to-USD conversion rate.",
        context={"pair": pair},
    )


def get_active_fx_sessions(utc_dt: datetime | None = None) -> list[str]:
    """Return active global FX trading sessions for a given UTC timestamp."""
    dt = utc_dt.astimezone(UTC) if utc_dt else datetime.now(tz=UTC)
    hour = dt.hour
    sessions: list[str] = []
    if hour >= 22 or hour < 7:
        sessions.append("Sydney")
    if 0 <= hour < 9:
        sessions.append("Tokyo")
    if 8 <= hour < 17:
        sessions.append("London")
    if 13 <= hour < 22:
        sessions.append("New York")
    return sessions


def calculate_correlation(series_a: list[float], series_b: list[float]) -> float:
    """Compute Pearson correlation coefficient between two equal-length series."""
    if len(series_a) != len(series_b) or len(series_a) < 2:
        raise MarketDataError(
            "Correlation requires equal-length series with at least 2 points.",
            context={"len_a": len(series_a), "len_b": len(series_b)},
        )
    n = len(series_a)
    mean_a = sum(series_a) / n
    mean_b = sum(series_b) / n
    cov = sum((a - mean_a) * (b - mean_b) for a, b in zip(series_a, series_b, strict=True))
    var_a = sum((a - mean_a) ** 2 for a in series_a)
    var_b = sum((b - mean_b) ** 2 for b in series_b)
    denom = math.sqrt(var_a * var_b)
    if denom == 0:
        return 0.0
    return round(cov / denom, 6)


def build_forex_pair_metrics(
    pair: str,
    exchange_rate: float,
    attribution: ProviderAttribution,
    *,
    bid: float | None = None,
    ask: float | None = None,
    central_bank_rate_diff_pct: float | None = None,
    swap_long: float | None = None,
    swap_short: float | None = None,
) -> ForexPairMetrics:
    """Build a complete ForexPairMetrics record from a quote and metadata."""
    norm, base, quote = normalize_fx_pair(pair)
    pip_size = calculate_pip_size(norm)
    spread_pips = (
        round((ask - bid) / pip_size, 2)
        if (bid is not None and ask is not None and ask >= bid)
        else None
    )
    pip_val: float | None = None
    if base == "USD" or quote == "USD":
        pip_val = calculate_pip_value_usd(norm, exchange_rate, lots=1.0)

    return ForexPairMetrics(
        pair=norm,
        base_currency=base,
        quote_currency=quote,
        category=classify_forex_pair(norm),
        exchange_rate=exchange_rate,
        pip_size=pip_size,
        pip_value_per_standard_lot_usd=pip_val,
        spread_pips=spread_pips,
        swap_long=swap_long,
        swap_short=swap_short,
        central_bank_rate_diff_pct=central_bank_rate_diff_pct,
        active_sessions=get_active_fx_sessions(attribution.data_timestamp),
        attribution=attribution,
    )


def calculate_annualized_funding_rate(
    rate_per_interval: float, *, intervals_per_day: int = 3
) -> float:
    """Annualize a perpetual futures funding rate (default 3x/day = 8h intervals)."""
    return round(rate_per_interval * intervals_per_day * 365.0 * 100.0, 4)


def evaluate_stablecoin_peg(price_usd: float, *, tolerance_bps: float = 50.0) -> dict[str, object]:
    """Evaluate stablecoin peg deviation from $1.00 in basis points."""
    if price_usd <= 0:
        raise MarketDataError(
            "Stablecoin price must be positive.", context={"price_usd": price_usd}
        )
    deviation_bps = round(abs(price_usd - 1.0) * 10_000.0, 2)
    return {
        "price_usd": price_usd,
        "deviation_bps": deviation_bps,
        "within_peg": deviation_bps <= tolerance_bps,
    }
