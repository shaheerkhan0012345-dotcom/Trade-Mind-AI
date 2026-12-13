"""Unified multi-market data schemas with provider attribution and freshness."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from trademind.core.models import AssetClass, OHLCVBar


class DataFreshness(StrEnum):
    """Explicit classification of market data timeliness."""

    REAL_TIME = "real_time"
    DELAYED = "delayed"
    CACHED = "cached"
    STALE = "stale"
    UNAVAILABLE = "unavailable"


class ForexPairCategory(StrEnum):
    MAJOR = "major"
    MINOR = "minor"
    EXOTIC = "exotic"


class CommodityCategory(StrEnum):
    METALS = "metals"
    ENERGY = "energy"
    AGRICULTURE = "agriculture"


class ProviderAttribution(BaseModel):
    """Provenance, timing, and freshness metadata for every market-data payload."""

    provider: str
    endpoint: str
    fetched_at: datetime
    data_timestamp: datetime
    freshness: DataFreshness
    is_delayed: bool = False
    delay_seconds: float = Field(default=0.0, ge=0.0)
    rate_limit_remaining: int | None = None


class MarketQuote(BaseModel):
    """Unified quote across crypto, forex, stocks, indices, and commodities."""

    symbol: str
    asset_class: AssetClass
    last_price: float = Field(gt=0.0)
    bid: float | None = Field(default=None, gt=0.0)
    ask: float | None = Field(default=None, gt=0.0)
    spread: float | None = Field(default=None, ge=0.0)
    volume_24h: float | None = Field(default=None, ge=0.0)
    change_pct_24h: float | None = None
    currency: str = "USD"
    attribution: ProviderAttribution


class OHLCVSeries(BaseModel):
    """Normalized historical OHLCV bars paired with provider attribution."""

    symbol: str
    asset_class: AssetClass
    bars: list[OHLCVBar]
    attribution: ProviderAttribution


class CryptoMarketMetrics(BaseModel):
    """Extended cryptocurrency market, tokenomics, derivatives, and dominance metrics."""

    symbol: str
    coin_id: str | None = None
    price_usd: float = Field(gt=0.0)
    market_cap_usd: float | None = Field(default=None, ge=0.0)
    volume_24h_usd: float | None = Field(default=None, ge=0.0)
    circulating_supply: float | None = Field(default=None, ge=0.0)
    total_supply: float | None = Field(default=None, ge=0.0)
    max_supply: float | None = Field(default=None, gt=0.0)
    btc_dominance_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    funding_rate: float | None = None
    open_interest: float | None = Field(default=None, ge=0.0)
    liquidation_24h_usd: float | None = Field(default=None, ge=0.0)
    is_stablecoin: bool = False
    token_unlock_note: str | None = None
    on_chain_note: str | None = None
    attribution: ProviderAttribution


class ForexPairMetrics(BaseModel):
    """Forex pair classification, pip mechanics, carry, and session context."""

    pair: str
    base_currency: str
    quote_currency: str
    category: ForexPairCategory
    exchange_rate: float = Field(gt=0.0)
    pip_size: float = Field(gt=0.0)
    pip_value_per_standard_lot_usd: float | None = Field(default=None, gt=0.0)
    spread_pips: float | None = Field(default=None, ge=0.0)
    swap_long: float | None = None
    swap_short: float | None = None
    central_bank_rate_diff_pct: float | None = None
    active_sessions: list[str] = Field(default_factory=list)
    attribution: ProviderAttribution


class EquityFundamentals(BaseModel):
    """Equity, ETF, and index fundamental and corporate-action metadata."""

    symbol: str
    company_name: str
    exchange: str | None = None
    sector: str | None = None
    industry: str | None = None
    is_etf: bool = False
    market_cap: float | None = Field(default=None, ge=0.0)
    revenue: float | None = None
    eps: float | None = None
    pe_ratio: float | None = None
    dividend_yield_pct: float | None = Field(default=None, ge=0.0)
    next_earnings_date: str | None = None
    corporate_actions_note: str | None = None
    attribution: ProviderAttribution


class CommodityMetrics(BaseModel):
    """Commodity spot/futures quote, unit specification, and supply/inventory context."""

    symbol: str
    name: str
    category: CommodityCategory
    unit: str
    contract_code: str | None = None
    price: float = Field(gt=0.0)
    currency: str = "USD"
    inventory_level: str | None = None
    supply_demand_note: str | None = None
    attribution: ProviderAttribution


class ProviderHealthStatus(BaseModel):
    """Health check result for a market-data provider."""

    provider: str
    healthy: bool
    latency_ms: float = Field(ge=0.0)
    checked_at: datetime
    message: str = "OK"
