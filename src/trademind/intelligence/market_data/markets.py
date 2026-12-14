"""Market-specific profiles, session schedules, and expected-gap rules for all 5 markets."""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from trademind.core.models import AssetClass, Timeframe


class MarketProfile(BaseModel):
    """Explicit operational rules and constraints for an asset class."""

    asset_class: AssetClass
    trading_hours: str
    has_weekend_closure: bool
    has_intraday_breaks: bool
    volume_reliable_by_default: bool
    default_currency: str
    preferred_providers: list[str] = Field(default_factory=list)
    supported_timeframes: list[Timeframe] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


MARKET_PROFILES: dict[AssetClass, MarketProfile] = {
    AssetClass.CRYPTO: MarketProfile(
        asset_class=AssetClass.CRYPTO,
        trading_hours="24/7 continuous",
        has_weekend_closure=False,
        has_intraday_breaks=False,
        volume_reliable_by_default=True,
        default_currency="USDT",
        preferred_providers=["binance", "coingecko"],
        supported_timeframes=list(Timeframe),
        notes=[
            "24/7 market with no weekend closures.",
            "CoinGecko /ohlc omits volume (0.0); use Binance for volume-confirmed strategies.",
        ],
    ),
    AssetClass.FOREX: MarketProfile(
        asset_class=AssetClass.FOREX,
        trading_hours="Sun 22:00 UTC - Fri 22:00 UTC (Sydney/Tokyo/London/New York)",
        has_weekend_closure=True,
        has_intraday_breaks=False,
        volume_reliable_by_default=False,
        default_currency="USD",
        preferred_providers=["finnhub", "fmp", "alphavantage"],
        supported_timeframes=[Timeframe.H1, Timeframe.H4, Timeframe.D1, Timeframe.W1],
        notes=[
            "OTC decentralized market: tick volume is broker-specific, not centralized.",
            "Weekend gaps between Friday 22:00 UTC and Sunday 22:00 UTC are expected.",
            "Spread widening occurs around session rollovers (21:00-23:00 UTC) and macro releases.",
        ],
    ),
    AssetClass.EQUITY: MarketProfile(
        asset_class=AssetClass.EQUITY,
        trading_hours="Exchange hours (e.g. NYSE/NASDAQ 14:30-21:00 UTC; 13:30-20:00 UTC EDT)",
        has_weekend_closure=True,
        has_intraday_breaks=True,
        volume_reliable_by_default=True,
        default_currency="USD",
        preferred_providers=["finnhub", "fmp", "alphavantage"],
        supported_timeframes=[Timeframe.D1, Timeframe.W1, Timeframe.H1, Timeframe.H4],
        notes=[
            "Overnight, weekend, and exchange holiday gaps are expected.",
            "Verify split/dividend adjustments and delayed vs real-time quote attribution.",
        ],
    ),
    AssetClass.INDEX: MarketProfile(
        asset_class=AssetClass.INDEX,
        trading_hours="Underlying cash index exchange hours",
        has_weekend_closure=True,
        has_intraday_breaks=True,
        volume_reliable_by_default=False,
        default_currency="USD",
        preferred_providers=["finnhub", "fmp"],
        supported_timeframes=[Timeframe.D1, Timeframe.W1, Timeframe.H1, Timeframe.H4],
        notes=[
            "Benchmark cash indices (SPX/^GSPC, NDX, DJI) are non-tradable reference series; "
            "use ETF proxies (SPY, QQQ) or index futures for tradable execution/volume.",
        ],
    ),
    AssetClass.COMMODITY: MarketProfile(
        asset_class=AssetClass.COMMODITY,
        trading_hours="Futures/spot exchange hours (nearly 23h/5d with daily maintenance break)",
        has_weekend_closure=True,
        has_intraday_breaks=True,
        volume_reliable_by_default=True,
        default_currency="USD",
        preferred_providers=["fmp", "alphavantage"],
        supported_timeframes=[Timeframe.D1, Timeframe.W1],
        notes=[
            "Distinguish spot benchmarks (WTI, BRENT) from futures contracts (GC, SI, CL, NG) "
            "which carry contract expiry and rollover basis risk.",
            "Configured adapters currently provide D1 daily commodity bars.",
        ],
    ),
}


def get_market_profile(asset_class: AssetClass) -> MarketProfile:
    return MARKET_PROFILES[asset_class]


def detect_market_session(asset_class: AssetClass, ts: datetime) -> str:
    """Classify the active trading session for a UTC timestamp."""
    utc_ts = ts.astimezone(UTC) if ts.tzinfo else ts.replace(tzinfo=UTC)
    if asset_class == AssetClass.CRYPTO:
        return "crypto_24_7"

    weekday = utc_ts.weekday()  # Mon=0 .. Sun=6
    hour = utc_ts.hour
    if weekday == 5 or (weekday == 4 and hour >= 22) or (weekday == 6 and hour < 22):
        return "weekend_closed"

    if asset_class == AssetClass.FOREX:
        if 13 <= hour < 17:
            return "london_ny_overlap"
        if 8 <= hour < 17:
            return "london"
        if 13 <= hour < 22:
            return "new_york"
        if 0 <= hour < 9:
            return "tokyo"
        return "sydney_rollover"

    # Equities / Indices / Commodities (US cash window approx 13:30-21:00 UTC)
    if 13 <= hour < 21:
        return "regular_session"
    return "after_hours_or_closed"


def is_expected_market_gap(asset_class: AssetClass, prev_ts: datetime, curr_ts: datetime) -> bool:
    """Return True when a gap between bars is explained by standard weekend/session closures."""
    profile = MARKET_PROFILES[asset_class]
    if not profile.has_weekend_closure:
        return False
    p_utc = prev_ts.astimezone(UTC) if prev_ts.tzinfo else prev_ts.replace(tzinfo=UTC)
    c_utc = curr_ts.astimezone(UTC) if curr_ts.tzinfo else curr_ts.replace(tzinfo=UTC)
    delta_hours = (c_utc - p_utc).total_seconds() / 3600.0
    if delta_hours <= 0:
        return False
    # Weekend closure (~48h-72h across Fri -> Mon)
    if p_utc.weekday() == 4 and c_utc.weekday() in (6, 0) and delta_hours <= 80.0:
        return True
    # Equity/Index overnight or 3-day holiday gap
    return bool(profile.has_intraday_breaks and delta_hours <= 24.0)
