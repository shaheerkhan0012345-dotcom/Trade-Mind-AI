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
from trademind.intelligence.market_data.coingecko import CoinGeckoAdapter
from trademind.intelligence.market_data.finnhub import FinnhubAdapter
from trademind.intelligence.market_data.fmp import FMPAdapter
from trademind.intelligence.market_data.registry import (
    MarketDataRegistry,
    assert_realtime_or_allowed,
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

__all__ = [
    "COMMODITY_SPECS",
    "AlphaVantageAdapter",
    "BaseMarketDataAdapter",
    "BinanceAdapter",
    "CoinGeckoAdapter",
    "CommodityCategory",
    "CommodityMetrics",
    "CryptoMarketMetrics",
    "DataFreshness",
    "EquityFundamentals",
    "FMPAdapter",
    "FinnhubAdapter",
    "ForexPairCategory",
    "ForexPairMetrics",
    "MarketDataRegistry",
    "MarketQuote",
    "OHLCVSeries",
    "ProviderAttribution",
    "ProviderHealthStatus",
    "assert_realtime_or_allowed",
    "build_forex_pair_metrics",
    "calculate_annualized_funding_rate",
    "calculate_correlation",
    "calculate_lot_units",
    "calculate_pip_size",
    "calculate_pip_value_usd",
    "classify_forex_pair",
    "classify_freshness",
    "evaluate_stablecoin_peg",
    "get_active_fx_sessions",
    "normalize_timestamp",
]
