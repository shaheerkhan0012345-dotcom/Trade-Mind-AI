"""Standardized JSON/Markdown schemas for Trade Signals and Risk Governance."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from trademind.core.models import AssetClass, SignalDirection, Timeframe, TradeSignal
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


class ConfidenceTier(StrEnum):
    HIGH = "high"
    MODERATE = "moderate"
    LOW = "low"
    NONE = "none"


class ConfidenceAssessment(BaseModel):
    """Evidence-based confidence assessment (explicitly NOT win probability)."""

    score: float = Field(ge=0.0, le=1.0)
    tier: ConfidenceTier
    calibration_note: str = (
        "Evidence alignment score only; NOT a calibrated historical win probability."
    )
    quality_factors: dict[str, float] = Field(default_factory=dict)


class InstrumentSpec(BaseModel):
    """Asset-class-specific contract, lot, margin, and friction specification."""

    symbol: str
    asset_class: AssetClass
    contract_multiplier: float = Field(default=1.0, gt=0.0)
    pip_size: float | None = Field(default=None, gt=0.0)
    pip_value_per_lot: float | None = Field(default=None, gt=0.0)
    lot_units: float = Field(default=1.0, gt=0.0)
    fee_bps_per_side: float = Field(default=5.0, ge=0.0)
    slippage_bps_per_side: float = Field(default=3.0, ge=0.0)
    leverage: float = Field(default=1.0, ge=1.0, le=50.0)
    maintenance_margin_rate: float = Field(default=0.25, gt=0.0, le=1.0)


class PortfolioState(BaseModel):
    """Current account and open-portfolio risk state."""

    account_equity: float = Field(gt=0.0)
    daily_pnl_pct: float = 0.0
    current_drawdown_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    open_risk_pct: float = Field(default=0.0, ge=0.0)
    open_notional_value: float = Field(default=0.0, ge=0.0)
    open_symbols: list[str] = Field(default_factory=list)


class RiskPolicy(BaseModel):
    """Configurable risk-management limits."""

    max_risk_per_trade_pct: float = Field(default=1.0, gt=0.0, le=10.0)
    max_exposure_pct: float = Field(default=100.0, gt=0.0, le=500.0)
    max_daily_loss_pct: float = Field(default=3.0, gt=0.0, le=25.0)
    max_drawdown_pct: float = Field(default=10.0, gt=0.0, le=50.0)
    max_portfolio_risk_pct: float = Field(default=5.0, gt=0.0, le=25.0)
    max_correlated_positions: int = Field(default=2, ge=1, le=20)
    min_risk_reward_ratio: float = Field(default=1.5, ge=1.0, le=20.0)
    volatility_high_atr_pct: float = Field(default=3.5, gt=0.0)


class PositionSizingResult(BaseModel):
    """Output of asset-aware, friction-adjusted position sizing."""

    approved: bool
    position_size: float = Field(default=0.0, ge=0.0)
    size_unit: str = "units"
    risk_amount: float = Field(default=0.0, ge=0.0)
    notional_value: float = Field(default=0.0, ge=0.0)
    margin_required: float = Field(default=0.0, ge=0.0)
    estimated_fees_and_slippage: float = Field(default=0.0, ge=0.0)
    estimated_liquidation_price: float | None = None
    volatility_scale_factor: float = Field(default=1.0, gt=0.0, le=1.0)
    rejection_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class StructuredTradeSignal(BaseModel):
    """Complete 22-field standardized trading signal (LONG, SHORT, or NO_TRADE)."""

    signal_id: str
    asset: str
    exchange_or_provider: str
    market_type: AssetClass
    direction: TradeDecision
    trading_style: TradingStyle
    timeframe: Timeframe
    data_timestamp: datetime
    entry_price: float | None = Field(default=None, gt=0.0)
    entry_zone: tuple[float, float] | None = None
    stop_loss: float | None = Field(default=None, gt=0.0)
    take_profit_1: float | None = Field(default=None, gt=0.0)
    take_profit_2: float | None = Field(default=None, gt=0.0)
    take_profit_3: float | None = Field(default=None, gt=0.0)
    risk_reward: float | None = Field(default=None, gt=0.0)
    position_size: float = Field(default=0.0, ge=0.0)
    size_unit: str = "units"
    risk_amount: float = Field(default=0.0, ge=0.0)
    supporting_technical_evidence: list[str] = Field(default_factory=list)
    supporting_news_evidence: list[str] = Field(default_factory=list)
    market_conditions: str
    invalidation_conditions: list[str] = Field(default_factory=list)
    signal_expiry: datetime
    confidence_assessment: ConfidenceAssessment
    data_limitations: list[str] = Field(default_factory=list)
    strategy_name: str | None = None
    risk_warnings: list[str] = Field(default_factory=list)

    def to_core_signal(self) -> TradeSignal | None:
        """Convert executable LONG/SHORT signal to core Layer 2 TradeSignal."""
        if (
            self.direction == TradeDecision.NO_TRADE
            or self.entry_price is None
            or self.stop_loss is None
            or self.take_profit_1 is None
            or self.risk_reward is None
        ):
            return None
        core_dir = (
            SignalDirection.LONG if self.direction == TradeDecision.LONG else SignalDirection.SHORT
        )
        return TradeSignal(
            signal_id=self.signal_id,
            symbol=self.asset,
            direction=core_dir,
            timeframe=self.timeframe,
            strategy_name=self.strategy_name or "unspecified",
            entry_price=self.entry_price,
            stop_loss=self.stop_loss,
            take_profit=self.take_profit_1,
            confidence=self.confidence_assessment.score,
            risk_reward_ratio=self.risk_reward,
            generated_at=self.data_timestamp,
            invalidation_reason="; ".join(self.invalidation_conditions) or "Stop-loss hit",
            rationale="; ".join(self.supporting_technical_evidence),
        )
