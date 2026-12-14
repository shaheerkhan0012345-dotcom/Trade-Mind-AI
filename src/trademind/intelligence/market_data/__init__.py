"""Layer 2: Multi-market data providers, unified schemas, and analytics."""

from trademind.intelligence.market_data.alphavantage import AlphaVantageAdapter
from trademind.intelligence.market_data.analytics import (
    COMMODITY_SPECS,
    build_forex_pair_metrics,
    calculate_annualized_funding_rate,
    calculate_correlation,
    calculate_lot_units,
    calculate_pip_size,
    calculate_pip_value_usd,
    classify_forex_pair,
    evaluate_stablecoin_peg,
    get_active_fx_sessions,
)
from trademind.intelligence.market_data.base import (
    BaseMarketDataAdapter,
    classify_freshness,
    normalize_timestamp,
)
from trademind.intelligence.market_data.binance import BinanceAdapter
from trademind.intelligence.market_data.capabilities import (
    PROVIDER_CAPABILITIES,
    ProviderCapabilities,
    assert_provider_supports,
    get_provider_capabilities,
)
from trademind.intelligence.market_data.coingecko import CoinGeckoAdapter
from trademind.intelligence.market_data.fallback import (
    FallbackFetchResult,
    FallbackMarketDataClient,
)
from trademind.intelligence.market_data.finnhub import FinnhubAdapter
from trademind.intelligence.market_data.fmp import FMPAdapter
from trademind.intelligence.market_data.markets import (
    MARKET_PROFILES,
    MarketProfile,
    detect_market_session,
    get_market_profile,
    is_expected_market_gap,
)
from trademind.intelligence.market_data.normalizer import (
    DataQualityTier,
    MarketDataNormalizer,
    NormalizationResult,
    NormalizedCandle,
    normalize_symbol_format,
)
from trademind.intelligence.market_data.registry import (
    MarketDataRegistry,
    assert_realtime_or_allowed,
)
from trademind.intelligence.market_data.resolver import (
    MarketReadinessStatus,
    ResolvedMarketRequest,
    evaluate_market_readiness,
    resolve_conversational_request,
)
from trademind.intelligence.market_data.schemas import (
    CommodityCategory,
    CommodityMetrics,
    CryptoMarketMetrics,
    DataFreshness,
    EquityFundamentals,
    ForexPairCategory,
    ForexPairMetrics,
    MarketQuote,
    OHLCVSeries,
    ProviderAttribution,
    ProviderHealthStatus,
)
from trademind.intelligence.market_data.symbols import map_symbol_for_provider

__all__ = [
    "COMMODITY_SPECS",
    "MARKET_PROFILES",
    "PROVIDER_CAPABILITIES",
    "AlphaVantageAdapter",
    "BaseMarketDataAdapter",
    "BinanceAdapter",
    "CoinGeckoAdapter",
    "CommodityCategory",
    "CommodityMetrics",
    "CryptoMarketMetrics",
    "DataFreshness",
    "DataQualityTier",
    "EquityFundamentals",
    "FMPAdapter",
    "FallbackFetchResult",
    "FallbackMarketDataClient",
    "FinnhubAdapter",
    "ForexPairCategory",
    "ForexPairMetrics",
    "MarketDataNormalizer",
    "MarketDataRegistry",
    "MarketProfile",
    "MarketQuote",
    "MarketReadinessStatus",
    "NormalizationResult",
    "NormalizedCandle",
    "OHLCVSeries",
    "ProviderAttribution",
    "ProviderCapabilities",
    "ProviderHealthStatus",
    "ResolvedMarketRequest",
    "assert_provider_supports",
    "assert_realtime_or_allowed",
    "build_forex_pair_metrics",
    "calculate_annualized_funding_rate",
    "calculate_correlation",
    "calculate_lot_units",
    "calculate_pip_size",
    "calculate_pip_value_usd",
    "classify_forex_pair",
    "classify_freshness",
    "detect_market_session",
    "evaluate_market_readiness",
    "evaluate_stablecoin_peg",
    "get_active_fx_sessions",
    "get_market_profile",
    "get_provider_capabilities",
    "is_expected_market_gap",
    "map_symbol_for_provider",
    "normalize_symbol_format",
    "normalize_timestamp",
    "resolve_conversational_request",
]
