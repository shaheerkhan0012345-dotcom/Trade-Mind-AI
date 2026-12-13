"""Structured output schemas for Technical, Price Action, SMC, and MTF Analysis."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from trademind.core.models import MarketAnalysis, MarketRegime, SignalDirection, Timeframe


class SwingPoint(BaseModel):
    index: int
    timestamp: datetime
    price: float
    kind: str  # "high" | "low"


class CandlestickPatternHit(BaseModel):
    name: str
    direction: SignalDirection
    index: int
    timestamp: datetime
    description: str


class PriceActionAnalysis(BaseModel):
    trend: MarketRegime
    direction_bias: SignalDirection
    structure_sequence: list[str] = Field(default_factory=list)  # e.g. ["HH", "HL", "HH"]
    support_levels: list[float] = Field(default_factory=list)
    resistance_levels: list[float] = Field(default_factory=list)
    breakout_detected: bool = False
    breakdown_detected: bool = False
    retest_detected: bool = False
    consolidating: bool = False
    reversal_candidates: list[str] = Field(default_factory=list)
    candlestick_patterns: list[CandlestickPatternHit] = Field(default_factory=list)
    chart_formations: list[str] = Field(default_factory=list)


class FairValueGap(BaseModel):
    direction: SignalDirection
    lower: float
    upper: float
    index: int
    timestamp: datetime
    mitigated: bool = False


class OrderBlock(BaseModel):
    direction: SignalDirection
    lower: float
    upper: float
    index: int
    timestamp: datetime


class LiquidityEvent(BaseModel):
    kind: str  # "equal_highs", "equal_lows", "buy_side_sweep", "sell_side_sweep"
    level: float
    timestamp: datetime


class DealingRange(BaseModel):
    high: float
    low: float
    equilibrium: float
    current_zone: str  # "premium" | "discount" | "equilibrium"


class SMCAnalysis(BaseModel):
    bos_events: list[str] = Field(default_factory=list)
    choch_events: list[str] = Field(default_factory=list)
    mss_events: list[str] = Field(default_factory=list)
    order_blocks: list[OrderBlock] = Field(default_factory=list)
    fair_value_gaps: list[FairValueGap] = Field(default_factory=list)
    liquidity_events: list[LiquidityEvent] = Field(default_factory=list)
    dealing_range: DealingRange | None = None
    subjectivity_and_limitations: list[str] = Field(default_factory=list)


class OrderBookSnapshot(BaseModel):
    bid_depth_total: float = Field(ge=0.0)
    ask_depth_total: float = Field(ge=0.0)
    imbalance_ratio: float = Field(ge=-1.0, le=1.0)


class TradeTick(BaseModel):
    price: float = Field(gt=0.0)
    size: float = Field(ge=0.0)
    is_buyer_maker: bool  # True => aggressive sell at bid; False => aggressive buy at ask


class VolumeOrderFlowAnalysis(BaseModel):
    latest_volume: float = Field(ge=0.0)
    average_volume: float = Field(ge=0.0)
    relative_volume: float = Field(ge=0.0)
    volume_spike: bool = False
    poc_price: float | None = None
    value_area_low: float | None = None
    value_area_high: float | None = None
    vwap_price: float | None = None
    price_vs_vwap: str = "unavailable"
    volume_delta: float | None = None
    cumulative_volume_delta: float | None = None
    open_interest: float | None = None
    order_book_imbalance: float | None = None
    liquidation_24h_usd: float | None = None
    unavailable_metrics: list[str] = Field(default_factory=list)


class MomentumSummary(BaseModel):
    rsi_14: float | None = None
    macd_hist: float | None = None
    stoch_k: float | None = None
    roc_12: float | None = None
    bias: SignalDirection = SignalDirection.NEUTRAL


class DataQualityStatus(StrEnum):
    VALID = "valid"
    INCOMPLETE_CANDLE_FILTERED = "incomplete_candle_filtered"
    INCONSISTENT_INTERVALS = "inconsistent_intervals"


class TechnicalAnalysisReport(BaseModel):
    """Complete structured output for single-timeframe technical analysis."""

    symbol: str
    timeframe: Timeframe
    analyzed_at: datetime
    bars_analyzed: int
    data_quality: DataQualityStatus = DataQualityStatus.VALID
    trend: MarketRegime
    market_structure: PriceActionAnalysis
    smc: SMCAnalysis
    indicator_readings: dict[str, float] = Field(default_factory=dict)
    support_resistance: dict[str, list[float]] = Field(default_factory=dict)
    momentum: MomentumSummary
    volume: VolumeOrderFlowAnalysis
    liquidity_observations: list[str] = Field(default_factory=list)
    bullish_evidence: list[str] = Field(default_factory=list)
    bearish_evidence: list[str] = Field(default_factory=list)
    uncertainty: list[str] = Field(default_factory=list)
    data_limitations: list[str] = Field(default_factory=list)

    def to_market_analysis(self) -> MarketAnalysis:
        """Convert to core Layer 2 MarketAnalysis contract."""
        return MarketAnalysis(
            symbol=self.symbol,
            timeframe=self.timeframe,
            analyzed_at=self.analyzed_at,
            regime=self.trend,
            trend_bias=self.market_structure.direction_bias,
            key_support_levels=self.support_resistance.get("support", []),
            key_resistance_levels=self.support_resistance.get("resistance", []),
            volatility_note=(
                f"ATR(14)={self.indicator_readings['atr_14']}"
                if "atr_14" in self.indicator_readings
                else None
            ),
            metadata={
                "bullish_evidence": self.bullish_evidence,
                "bearish_evidence": self.bearish_evidence,
                "uncertainty": self.uncertainty,
                "data_limitations": self.data_limitations,
            },
        )


class MultiTimeframeReport(BaseModel):
    """Aggregated multi-timeframe technical analysis report."""

    symbol: str
    analyzed_at: datetime
    timeframe_reports: dict[Timeframe, TechnicalAnalysisReport]
    alignment_bias: SignalDirection
    alignment_notes: list[str] = Field(default_factory=list)
