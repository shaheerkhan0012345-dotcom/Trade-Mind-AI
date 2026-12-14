"""Deterministic symbol mapping across providers and asset classes."""

from __future__ import annotations

from trademind.core.exceptions import MarketDataError
from trademind.core.models import AssetClass

_COINGECKO_ID_MAP: dict[str, str] = {
    "BTC": "bitcoin",
    "BTCUSDT": "bitcoin",
    "BTCUSD": "bitcoin",
    "ETH": "ethereum",
    "ETHUSDT": "ethereum",
    "ETHUSD": "ethereum",
    "SOL": "solana",
    "SOLUSDT": "solana",
    "BNB": "binancecoin",
    "BNBUSDT": "binancecoin",
    "XRP": "ripple",
    "XRPUSDT": "ripple",
    "ADA": "cardano",
    "DOGE": "dogecoin",
    "USDT": "tether",
    "USDC": "usd-coin",
}

_COMMODITY_PROVIDER_MAP: dict[str, dict[str, str]] = {
    "GC": {"fmp": "GCUSD", "alphavantage": "GOLD"},
    "SI": {"fmp": "SIUSD", "alphavantage": "SILVER"},
    "CL": {"fmp": "CLUSD", "alphavantage": "WTI"},
    "BZ": {"fmp": "BZUSD", "alphavantage": "BRENT"},
    "NG": {"fmp": "NGUSD", "alphavantage": "NATURAL_GAS"},
    "HG": {"fmp": "HGUSD", "alphavantage": "COPPER"},
    "ZC": {"fmp": "ZCUSD", "alphavantage": "CORN"},
    "ZW": {"fmp": "ZWUSD", "alphavantage": "WHEAT"},
}

_INDEX_PROVIDER_MAP: dict[str, dict[str, str]] = {
    "SPX": {"fmp": "^GSPC", "finnhub": "^GSPC"},
    "^GSPC": {"fmp": "^GSPC", "finnhub": "^GSPC"},
    "SPY": {"fmp": "SPY", "finnhub": "SPY", "alphavantage": "SPY"},
    "QQQ": {"fmp": "QQQ", "finnhub": "QQQ", "alphavantage": "QQQ"},
    "NDX": {"fmp": "^NDX", "finnhub": "^NDX"},
    "DJI": {"fmp": "^DJI", "finnhub": "^DJI"},
}


def map_symbol_for_provider(
    symbol: str,
    *,
    asset_class: AssetClass,
    provider: str,
) -> str:
    """Map canonical symbol to provider-specific format; never guess ambiguous symbols."""
    raw = symbol.strip().upper()
    if not raw:
        raise MarketDataError("Symbol must be non-empty.", context={"provider": provider})

    prov = provider.strip().lower()
    compact = raw.replace("/", "").replace("-", "")

    if asset_class == AssetClass.CRYPTO:
        if prov == "binance":
            if "/" in raw or "-" in raw:
                return compact
            if any(
                len(compact) > len(q) and compact.endswith(q)
                for q in ("USDT", "USDC", "BTC", "ETH", "FDUSD")
            ):
                return compact
            raise MarketDataError(
                "Ambiguous crypto symbol for Binance; specify quote currency (e.g. BTCUSDT).",
                context={"symbol": symbol, "provider": prov},
            )
        if prov == "coingecko":
            key = compact
            if key in _COINGECKO_ID_MAP:
                return _COINGECKO_ID_MAP[key]
            # Allow explicit lowercase CoinGecko coin_id if provided directly (e.g. 'bitcoin')
            if symbol.strip().islower() and symbol.strip().isalpha():
                return symbol.strip()
            raise MarketDataError(
                "Unsupported or unmapped CoinGecko crypto symbol.",
                context={"symbol": symbol, "provider": prov},
            )
        if prov in ("fmp", "finnhub", "alphavantage"):
            return compact

    elif asset_class == AssetClass.FOREX:
        if len(compact) != 6 or not compact.isalpha():
            raise MarketDataError(
                "Invalid Forex pair format; expected 6-letter pair (e.g. EUR/USD or EURUSD).",
                context={"symbol": symbol, "provider": prov},
            )
        base, quote = compact[:3], compact[3:]
        if prov == "finnhub":
            return f"OANDA:{base}_{quote}"
        if prov in ("fmp", "alphavantage"):
            return compact

    elif asset_class == AssetClass.COMMODITY:
        if raw in _COMMODITY_PROVIDER_MAP and prov in _COMMODITY_PROVIDER_MAP[raw]:
            return _COMMODITY_PROVIDER_MAP[raw][prov]
        if prov == "alphavantage" and raw in {
            "WTI",
            "BRENT",
            "NATURAL_GAS",
            "COPPER",
            "WHEAT",
            "CORN",
        }:
            return raw
        if prov == "fmp" and raw.endswith("USD"):
            return raw
        raise MarketDataError(
            "Unsupported commodity symbol for provider.",
            context={"symbol": symbol, "provider": prov},
        )

    elif asset_class == AssetClass.INDEX:
        if raw in _INDEX_PROVIDER_MAP and prov in _INDEX_PROVIDER_MAP[raw]:
            return _INDEX_PROVIDER_MAP[raw][prov]
        if prov in ("fmp", "finnhub", "alphavantage") and raw.isalnum():
            return raw
        raise MarketDataError(
            "Unsupported index symbol for provider.",
            context={"symbol": symbol, "provider": prov},
        )

    elif asset_class == AssetClass.EQUITY:
        if prov in ("finnhub", "fmp", "alphavantage") and raw.replace(".", "").isalnum():
            return raw
        raise MarketDataError(
            "Unsupported equity symbol or provider.",
            context={"symbol": symbol, "provider": prov},
        )

    raise MarketDataError(
        f"Provider '{provider}' does not support symbol mapping for '{asset_class.value}'.",
        context={"symbol": symbol, "asset_class": asset_class.value, "provider": prov},
    )
