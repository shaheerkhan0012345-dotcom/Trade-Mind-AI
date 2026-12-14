"""Provider capability detection across asset classes, timeframes, and auth."""

from __future__ import annotations

from pydantic import BaseModel, Field

from trademind.core.exceptions import MarketDataError
from trademind.core.models import AssetClass, Timeframe


class ProviderCapabilities(BaseModel):
    """Explicit capability matrix for a market-data provider."""

    provider: str
    supported_asset_classes: list[AssetClass]
    supported_timeframes: list[Timeframe]
    requires_api_key: bool
    supports_public_free_access: bool
    supports_live_quotes: bool
    rate_limit_note: str
    limitations: list[str] = Field(default_factory=list)


PROVIDER_CAPABILITIES: dict[str, ProviderCapabilities] = {
    "binance": ProviderCapabilities(
        provider="binance",
        supported_asset_classes=[AssetClass.CRYPTO],
        supported_timeframes=[
            Timeframe.M1,
            Timeframe.M5,
            Timeframe.M15,
            Timeframe.M30,
            Timeframe.H1,
            Timeframe.H4,
            Timeframe.D1,
            Timeframe.W1,
        ],
        requires_api_key=False,
        supports_public_free_access=True,
        supports_live_quotes=True,
        rate_limit_note="6,000 request weight/min per IP (HTTP 429/418 enforced).",
        limitations=["Cryptocurrency spot & USDS-M futures only."],
    ),
    "coingecko": ProviderCapabilities(
        provider="coingecko",
        supported_asset_classes=[AssetClass.CRYPTO],
        supported_timeframes=[Timeframe.H1, Timeframe.H4, Timeframe.D1, Timeframe.W1],
        requires_api_key=False,
        supports_public_free_access=True,
        supports_live_quotes=True,
        rate_limit_note="Demo key recommended (public ping free; /ohlc omits volume).",
        limitations=["OHLC endpoint returns 0.0 volume; coin_id format (e.g. 'bitcoin')."],
    ),
    "alphavantage": ProviderCapabilities(
        provider="alphavantage",
        supported_asset_classes=[AssetClass.EQUITY, AssetClass.FOREX, AssetClass.COMMODITY],
        supported_timeframes=[Timeframe.D1],
        requires_api_key=True,
        supports_public_free_access=False,
        supports_live_quotes=True,
        rate_limit_note="25 requests/day on free tier.",
        limitations=["Adapter currently supports D1 daily bars for equities."],
    ),
    "finnhub": ProviderCapabilities(
        provider="finnhub",
        supported_asset_classes=[AssetClass.EQUITY, AssetClass.INDEX, AssetClass.FOREX],
        supported_timeframes=[
            Timeframe.M1,
            Timeframe.M5,
            Timeframe.M15,
            Timeframe.M30,
            Timeframe.H1,
            Timeframe.H4,
            Timeframe.D1,
            Timeframe.W1,
        ],
        requires_api_key=True,
        supports_public_free_access=False,
        supports_live_quotes=True,
        rate_limit_note="60 requests/min, 30 req/sec burst on free tier.",
        limitations=["Historical candles may require paid tier depending on symbol/exchange."],
    ),
    "fmp": ProviderCapabilities(
        provider="fmp",
        supported_asset_classes=[
            AssetClass.EQUITY,
            AssetClass.INDEX,
            AssetClass.FOREX,
            AssetClass.COMMODITY,
        ],
        supported_timeframes=[Timeframe.D1],
        requires_api_key=True,
        supports_public_free_access=False,
        supports_live_quotes=True,
        rate_limit_note="Free tier has daily request caps; full /stable/ requires paid tier.",
        limitations=["Adapter currently supports D1 daily historical bars."],
    ),
}


def get_provider_capabilities(provider: str) -> ProviderCapabilities:
    key = provider.strip().lower()
    if key not in PROVIDER_CAPABILITIES:
        raise MarketDataError(
            "Unknown market-data provider capabilities.",
            context={"provider": provider, "known": sorted(PROVIDER_CAPABILITIES.keys())},
        )
    return PROVIDER_CAPABILITIES[key]


def assert_provider_supports(
    provider: str, asset_class: AssetClass, timeframe: Timeframe
) -> ProviderCapabilities:
    """Validate that a provider supports both the requested asset class and timeframe."""
    caps = get_provider_capabilities(provider)
    if asset_class not in caps.supported_asset_classes:
        raise MarketDataError(
            f"Provider '{provider}' does not support asset class '{asset_class.value}'.",
            context={"provider": provider, "asset_class": asset_class.value},
        )
    if timeframe not in caps.supported_timeframes:
        raise MarketDataError(
            f"Provider '{provider}' does not support timeframe '{timeframe.value}'.",
            context={"provider": provider, "timeframe": timeframe.value},
        )
    return caps
