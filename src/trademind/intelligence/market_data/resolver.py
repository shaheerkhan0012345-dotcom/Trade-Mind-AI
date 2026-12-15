"""Conversational multi-market request resolver and readiness evaluator."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from trademind.core.config import Settings, get_settings
from trademind.core.exceptions import MarketDataError
from trademind.core.models import AssetClass, Timeframe
from trademind.intelligence.market_data.analytics import normalize_fx_pair
from trademind.intelligence.market_data.capabilities import PROVIDER_CAPABILITIES
from trademind.intelligence.market_data.markets import MARKET_PROFILES, get_market_profile
from trademind.intelligence.market_data.symbols import map_symbol_for_provider

_TIMEFRAME_PATTERNS: list[tuple[re.Pattern[str], Timeframe]] = [
    (re.compile(r"\b(?:1[\s-]*min(?:ute)?|1m)\b", re.I), Timeframe.M1),
    (re.compile(r"\b(?:5[\s-]*min(?:ute)?|5m)\b", re.I), Timeframe.M5),
    (re.compile(r"\b(?:15[\s-]*min(?:ute)?|15m)\b", re.I), Timeframe.M15),
    (re.compile(r"\b(?:30[\s-]*min(?:ute)?|30m)\b", re.I), Timeframe.M30),
    (re.compile(r"\b(?:1[\s-]*hour|hourly|1h)\b", re.I), Timeframe.H1),
    (re.compile(r"\b(?:4[\s-]*hour|4h)\b", re.I), Timeframe.H4),
    (re.compile(r"\b(?:daily|1[\s-]*day|1d)\b", re.I), Timeframe.D1),
    (re.compile(r"\b(?:weekly|1[\s-]*week|1w)\b", re.I), Timeframe.W1),
]

_NATURAL_ALIASES: dict[str, tuple[str, AssetClass, str]] = {
    "s&p 500": (
        "SPX",
        AssetClass.INDEX,
        "Benchmark cash index (SPX/^GSPC); non-tradable reference.",
    ),
    "s&p500": (
        "SPX",
        AssetClass.INDEX,
        "Benchmark cash index (SPX/^GSPC); non-tradable reference.",
    ),
    "sp500": ("SPX", AssetClass.INDEX, "Benchmark cash index (SPX/^GSPC); non-tradable reference."),
    "spx": ("SPX", AssetClass.INDEX, "Benchmark cash index (SPX/^GSPC); non-tradable reference."),
    "nasdaq 100": (
        "NDX",
        AssetClass.INDEX,
        "Benchmark cash index (NDX/^NDX); non-tradable reference.",
    ),
    "nasdaq": ("NDX", AssetClass.INDEX, "Benchmark cash index (NDX/^NDX); non-tradable reference."),
    "dow jones": (
        "DJI",
        AssetClass.INDEX,
        "Benchmark cash index (DJI/^DJI); non-tradable reference.",
    ),
    "gold": (
        "GC",
        AssetClass.COMMODITY,
        "Gold futures/spot (GC, USD/troy oz; contract rollover applies).",
    ),
    "xauusd": ("GC", AssetClass.COMMODITY, "Spot gold benchmark mapped to GC."),
    "silver": ("SI", AssetClass.COMMODITY, "Silver futures/spot (SI, USD/troy oz)."),
    "crude oil": ("CL", AssetClass.COMMODITY, "WTI crude oil futures/spot (CL, USD/barrel)."),
    "wti": ("CL", AssetClass.COMMODITY, "WTI crude oil futures/spot (CL, USD/barrel)."),
    "oil": ("CL", AssetClass.COMMODITY, "WTI crude oil futures/spot (CL, USD/barrel)."),
    "brent": ("BZ", AssetClass.COMMODITY, "Brent crude oil benchmark (BZ, USD/barrel)."),
    "natural gas": ("NG", AssetClass.COMMODITY, "Henry Hub natural gas (NG, USD/MMBtu)."),
    "bitcoin": ("BTCUSDT", AssetClass.CRYPTO, "24/7 crypto pair (defaulting to USDT quote)."),
    "ethereum": ("ETHUSDT", AssetClass.CRYPTO, "24/7 crypto pair (defaulting to USDT quote)."),
    "solana": ("SOLUSDT", AssetClass.CRYPTO, "24/7 crypto pair (defaulting to USDT quote)."),
    "apple": ("AAPL", AssetClass.EQUITY, "NASDAQ-listed equity (AAPL)."),
    "microsoft": ("MSFT", AssetClass.EQUITY, "NASDAQ-listed equity (MSFT)."),
    "nvidia": ("NVDA", AssetClass.EQUITY, "NASDAQ-listed equity (NVDA)."),
    "amazon": ("AMZN", AssetClass.EQUITY, "NASDAQ-listed equity (AMZN)."),
    "tesla": ("TSLA", AssetClass.EQUITY, "NASDAQ-listed equity (TSLA)."),
    "google": ("GOOGL", AssetClass.EQUITY, "NASDAQ-listed equity (GOOGL)."),
    "alphabet": ("GOOGL", AssetClass.EQUITY, "NASDAQ-listed equity (GOOGL)."),
    "meta": ("META", AssetClass.EQUITY, "NASDAQ-listed equity (META)."),
}

_KNOWN_FX_CCYS = frozenset({"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD"})


class ResolvedMarketRequest(BaseModel):
    """Structured result of resolving a conversational trading analysis request."""

    raw_query: str
    symbol: str
    asset_class: AssetClass
    timeframe: Timeframe
    preferred_providers: list[str] = Field(default_factory=list)
    provider_symbols: dict[str, str] = Field(default_factory=dict)
    instrument_note: str = ""
    session_schedule: str = ""
    limitations: list[str] = Field(default_factory=list)


class MarketReadinessStatus(BaseModel):
    """Explicit separation of configuration, reachability, retrieval, validation, and support."""

    symbol: str
    asset_class: AssetClass
    timeframe: Timeframe
    configured_provider: str | None = None
    provider_configured: bool = False
    provider_reachable: bool = False
    data_retrieved: bool = False
    data_validated: bool = False
    market_and_timeframe_supported: bool = False
    limitations: list[str] = Field(default_factory=list)


def _extract_timeframe(text: str, asset_class: AssetClass) -> Timeframe:
    for pattern, tf in _TIMEFRAME_PATTERNS:
        if pattern.search(text):
            return tf
    return Timeframe.H1 if asset_class == AssetClass.CRYPTO else Timeframe.D1


def resolve_conversational_request(query: str) -> ResolvedMarketRequest:
    """Resolve a natural-language request into canonical symbol, market, and timeframe."""
    cleaned = query.strip()
    if not cleaned:
        raise MarketDataError("Query must be non-empty.")

    low = cleaned.lower()
    symbol: str | None = None
    asset_class: AssetClass | None = None
    note = ""

    # 1. Check natural aliases first (e.g. 'S&P 500', 'gold', 'crude oil', 'bitcoin')
    for alias, (mapped_sym, mapped_cls, alias_note) in _NATURAL_ALIASES.items():
        if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", low):
            symbol = mapped_sym
            asset_class = mapped_cls
            note = alias_note
            break

    # 2. Check explicit ticker/pair tokens
    if symbol is None or asset_class is None:
        tokens = re.findall(r"\b[A-Za-z]{2,12}(?:[/-][A-Za-z]{2,6})?\b", cleaned)
        skip = {
            "analyze",
            "analyse",
            "check",
            "show",
            "get",
            "the",
            "on",
            "for",
            "in",
            "at",
            "timeframe",
            "chart",
            "price",
            "market",
            "hour",
            "hours",
            "daily",
            "weekly",
            "minute",
            "minutes",
            "please",
            "now",
            "today",
            "latest",
            "current",
            "stock",
            "stocks",
            "equity",
            "equities",
            "generate",
            "signal",
            "trade",
            "trading",
            "setup",
            "evaluate",
            "give",
            "1h",
            "4h",
            "1d",
            "1w",
            "1m",
            "5m",
            "15m",
            "30m",
        }
        candidates = [t for t in tokens if t.lower() not in skip]
        if not candidates:
            raise MarketDataError(
                "Could not identify an instrument in the request.",
                context={"query": query},
            )
        tok = candidates[0].upper()
        compact = tok.replace("/", "").replace("-", "")
        if compact.endswith(("USDT", "USDC", "FDUSD", "BTC", "ETH")) and len(compact) > 4:
            symbol = compact
            asset_class = AssetClass.CRYPTO
            note = "24/7 cryptocurrency spot pair."
        elif (
            len(compact) == 6
            and compact[:3] in _KNOWN_FX_CCYS
            and compact[3:] in _KNOWN_FX_CCYS
            and compact[:3] != compact[3:]
        ):
            symbol, _, _ = normalize_fx_pair(compact)
            asset_class = AssetClass.FOREX
            note = "Foreign exchange currency pair."
        elif tok in ("SPY", "QQQ", "NDX", "SPX", "DJI"):
            symbol = tok
            asset_class = AssetClass.INDEX
            note = "Index or index-tracking ETF."
        elif tok in ("GC", "SI", "CL", "BZ", "NG", "ZC", "ZW", "ZS"):
            symbol = tok
            asset_class = AssetClass.COMMODITY
            note = "Commodity benchmark/futures contract."
        elif tok.replace(".", "").isalpha() and 1 <= len(tok.replace(".", "")) <= 5:
            symbol = tok
            asset_class = AssetClass.EQUITY
            note = "Exchange-listed equity ticker."
        else:
            raise MarketDataError(
                f"Unrecognized or ambiguous instrument '{tok}'.",
                context={"query": query, "token": tok},
            )

    timeframe = _extract_timeframe(cleaned, asset_class)
    profile = get_market_profile(asset_class)

    provider_symbols: dict[str, str] = {}
    limitations = list(profile.notes)
    for prov in profile.preferred_providers:
        try:
            caps = PROVIDER_CAPABILITIES[prov]
            if timeframe not in caps.supported_timeframes:
                limitations.append(
                    f"Provider '{prov}' does not support timeframe '{timeframe.value}'."
                )
                continue
            provider_symbols[prov] = map_symbol_for_provider(
                symbol, asset_class=asset_class, provider=prov
            )
        except MarketDataError as exc:
            limitations.append(f"Provider '{prov}': {exc.message}")

    return ResolvedMarketRequest(
        raw_query=cleaned,
        symbol=symbol,
        asset_class=asset_class,
        timeframe=timeframe,
        preferred_providers=list(profile.preferred_providers),
        provider_symbols=provider_symbols,
        instrument_note=note,
        session_schedule=profile.trading_hours,
        limitations=limitations,
    )


def evaluate_market_readiness(
    resolved: ResolvedMarketRequest,
    *,
    settings: Settings | None = None,
) -> MarketReadinessStatus:
    """Assess configured vs supported status without fabricating external connectivity."""
    cfg = settings or get_settings()
    lims = list(resolved.limitations)

    if resolved.asset_class == AssetClass.CRYPTO:
        return MarketReadinessStatus(
            symbol=resolved.symbol,
            asset_class=resolved.asset_class,
            timeframe=resolved.timeframe,
            configured_provider="binance",
            provider_configured=True,
            provider_reachable=False,
            data_retrieved=False,
            data_validated=False,
            market_and_timeframe_supported=resolved.timeframe
            in MARKET_PROFILES[AssetClass.CRYPTO].supported_timeframes,
            limitations=lims,
        )

    configured_prov = cfg.market_data.provider.lower()
    has_key = bool(cfg.market_data.api_key and cfg.market_data.api_key.get_secret_value().strip())
    if configured_prov == "none" or not has_key:
        lims.append(
            f"No API key configured for {resolved.asset_class.value} market data "
            "(set TRADEMIND_MARKET_DATA__PROVIDER and TRADEMIND_MARKET_DATA__API_KEY)."
        )
        return MarketReadinessStatus(
            symbol=resolved.symbol,
            asset_class=resolved.asset_class,
            timeframe=resolved.timeframe,
            configured_provider=None if configured_prov == "none" else configured_prov,
            provider_configured=False,
            market_and_timeframe_supported=bool(resolved.provider_symbols),
            limitations=lims,
        )

    tf_ok = configured_prov in resolved.provider_symbols
    if not tf_ok:
        lims.append(
            f"Configured provider '{configured_prov}' does not support "
            f"{resolved.symbol} ({resolved.asset_class.value}, {resolved.timeframe.value})."
        )
    return MarketReadinessStatus(
        symbol=resolved.symbol,
        asset_class=resolved.asset_class,
        timeframe=resolved.timeframe,
        configured_provider=configured_prov,
        provider_configured=True,
        market_and_timeframe_supported=tf_ok,
        limitations=lims,
    )
