"""Phase 19.2: Realistic Trade Execution Simulation (Orders, Fees, Slippage, Sizing, Financing)."""

from __future__ import annotations

import math
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from trademind.core.models import AssetClass, OHLCVBar, OrderSide, OrderType


class SlippageModelKind(StrEnum):
    """Supported historical slippage estimation models."""

    FIXED_BPS = "fixed_bps"
    PERCENTAGE = "percentage"
    SPREAD_BASED = "spread_based"
    VOLUME_SENSITIVE = "volume_sensitive"


class SizingMode(StrEnum):
    """Supported position-sizing methodologies."""

    FIXED_QUANTITY = "fixed_quantity"
    FIXED_CAPITAL = "fixed_capital"
    FIXED_RISK_PCT = "fixed_risk_pct"
    VOLATILITY_ADJUSTED = "volatility_adjusted"


class FeeSchedule(BaseModel):
    """Configurable fee/commission schedule separating estimated vs provider-reported fees."""

    maker_fee_bps: float = Field(default=2.0, ge=0.0, le=500.0)
    taker_fee_bps: float = Field(default=5.0, ge=0.0, le=500.0)
    broker_commission_per_order: float = Field(default=0.0, ge=0.0)
    min_fee_per_order: float = Field(default=0.0, ge=0.0)
    fee_source: Literal["estimated_schedule", "provider_reported"] = "estimated_schedule"

    @classmethod
    def for_market(cls, asset_class: AssetClass) -> FeeSchedule:
        """Return conservative default estimated fee schedule for an asset class."""
        if asset_class == AssetClass.CRYPTO:
            return cls(maker_fee_bps=2.0, taker_fee_bps=5.0)
        if asset_class == AssetClass.FOREX:
            return cls(maker_fee_bps=0.0, taker_fee_bps=0.0, broker_commission_per_order=0.0)
        if asset_class == AssetClass.EQUITY:
            return cls(
                maker_fee_bps=1.0,
                taker_fee_bps=1.0,
                broker_commission_per_order=1.0,
                min_fee_per_order=1.0,
            )
        return cls(maker_fee_bps=2.0, taker_fee_bps=4.0, broker_commission_per_order=1.0)

    def compute_fee(self, notional: float, *, is_maker: bool) -> float:
        bps = self.maker_fee_bps if is_maker else self.taker_fee_bps
        raw = notional * (bps / 10_000.0) + self.broker_commission_per_order
        return max(self.min_fee_per_order, raw) if notional > 0 else 0.0


class SlippageConfig(BaseModel):
    """Configurable slippage and spread assumptions."""

    model: SlippageModelKind = SlippageModelKind.FIXED_BPS
    fixed_slippage_bps: float = Field(default=3.0, ge=0.0, le=500.0)
    percentage_slippage: float = Field(default=0.0003, ge=0.0, le=0.05)
    spread_bps: float = Field(default=2.0, ge=0.0, le=500.0)
    volume_impact_factor: float = Field(default=15.0, ge=0.0, le=1000.0)
    high_volatility_threshold_pct: float = Field(default=2.5, gt=0.0)
    high_volatility_multiplier: float = Field(default=1.5, ge=1.0, le=5.0)
    assumption_note: str = (
        "OHLCV historical bars do not contain historical bid/ask quotes; "
        "spread and slippage are conservative model estimates."
    )

    def estimate_bps(self, bar: OHLCVBar, *, order_qty: float) -> tuple[float, list[str]]:
        """Compute one-way slippage + half-spread in bps for a fill on `bar`."""
        notes: list[str] = []
        half_spread = self.spread_bps / 2.0
        if self.model == SlippageModelKind.FIXED_BPS:
            slip = self.fixed_slippage_bps
        elif self.model == SlippageModelKind.PERCENTAGE:
            slip = self.percentage_slippage * 10_000.0
        elif self.model == SlippageModelKind.SPREAD_BASED:
            slip = half_spread
        else:  # VOLUME_SENSITIVE
            if bar.volume > 0 and order_qty > 0:
                participation = min(1.0, order_qty / bar.volume)
                slip = self.fixed_slippage_bps + participation * self.volume_impact_factor
            else:
                slip = self.fixed_slippage_bps
                notes.append("Volume unavailable for volume-sensitive slippage; used fixed_bps.")

        bar_range_pct = ((bar.high - bar.low) / bar.open * 100.0) if bar.open > 0 else 0.0
        if bar_range_pct >= self.high_volatility_threshold_pct:
            slip *= self.high_volatility_multiplier
            notes.append("Applied high-volatility slippage multiplier.")

        return half_spread + slip, notes


class InstrumentConstraints(BaseModel):
    """Market- and instrument-specific contract, lot, precision, and leverage rules."""

    contract_multiplier: float = Field(default=1.0, gt=0.0)
    lot_size: float = Field(default=0.0001, gt=0.0)
    min_quantity: float = Field(default=0.0001, gt=0.0)
    quantity_precision: int = Field(default=4, ge=0, le=8)
    leverage: float = Field(default=1.0, ge=1.0, le=50.0)


class PositionSizingConfig(BaseModel):
    """Configurable position-sizing methodology."""

    mode: SizingMode = SizingMode.FIXED_RISK_PCT
    fixed_quantity: float = Field(default=1.0, gt=0.0)
    fixed_capital_amount: float = Field(default=10_000.0, gt=0.0)
    risk_per_trade_pct: float = Field(default=1.0, gt=0.0, le=10.0)
    target_volatility_pct: float = Field(default=1.5, gt=0.0, le=20.0)


class FinancingConfig(BaseModel):
    """Optional holding/financing costs (only applied when explicitly supplied)."""

    crypto_funding_rate_per_8h_bps: float = 0.0
    forex_swap_bps_per_day: float = 0.0
    equity_borrow_rate_annual_pct: float = 0.0
    futures_rollover_bps: float = 0.0
    financing_data_available: bool = False

    def compute_cost(
        self,
        *,
        asset_class: AssetClass,
        side: OrderSide,
        notional: float,
        entry_time: datetime,
        exit_time: datetime,
    ) -> float:
        if not self.financing_data_available or notional <= 0:
            return 0.0
        hours = max(0.0, (exit_time - entry_time).total_seconds() / 3600.0)
        days = hours / 24.0
        if asset_class == AssetClass.CRYPTO and self.crypto_funding_rate_per_8h_bps != 0.0:
            periods = hours / 8.0
            rate = (self.crypto_funding_rate_per_8h_bps / 10_000.0) * periods
            return notional * rate if side == OrderSide.BUY else -notional * rate
        if asset_class == AssetClass.FOREX and self.forex_swap_bps_per_day != 0.0:
            return notional * (self.forex_swap_bps_per_day / 10_000.0) * days
        if asset_class == AssetClass.EQUITY and side == OrderSide.SELL:
            return notional * (self.equity_borrow_rate_annual_pct / 100.0) * (days / 365.0)
        if asset_class == AssetClass.COMMODITY and self.futures_rollover_bps != 0.0:
            return notional * (self.futures_rollover_bps / 10_000.0) * (days / 30.0)
        return 0.0


class SimulatedOrderIntent(BaseModel):
    """Order intent emitted at bar close for realistic simulation on subsequent bars."""

    side: OrderSide
    order_type: OrderType = OrderType.MARKET
    limit_price: float | None = None
    stop_price: float | None = None
    quantity: float | None = None
    stop_loss: float
    take_profit: float
    atr_value: float | None = None
    expires_after_bars: int = Field(default=1, ge=1, le=50)


class ExecutionRecord(BaseModel):
    """Detailed audit record for every simulated trade execution."""

    order_id: str
    symbol: str
    side: OrderSide
    order_type: OrderType
    requested_entry: float
    simulated_fill_price: float
    filled_quantity: float
    fees: float
    fee_source: str
    slippage_cost: float
    financing_cost: float = 0.0
    exit_price: float
    gross_pnl: float
    net_pnl: float
    execution_reason: str
    entry_time: datetime
    exit_time: datetime


def calculate_position_size(
    *,
    equity: float,
    entry_price: float,
    stop_loss: float,
    sizing: PositionSizingConfig,
    constraints: InstrumentConstraints,
    atr_value: float | None = None,
) -> tuple[float, str | None]:
    """Compute instrument-constrained position size or return a rejection reason."""
    if equity <= 0 or entry_price <= 0:
        return 0.0, "Non-positive equity or entry price."

    stop_dist = abs(entry_price - stop_loss)
    if sizing.mode == SizingMode.FIXED_QUANTITY:
        raw_qty = sizing.fixed_quantity
    elif sizing.mode == SizingMode.FIXED_CAPITAL:
        raw_qty = sizing.fixed_capital_amount / (entry_price * constraints.contract_multiplier)
    elif sizing.mode == SizingMode.FIXED_RISK_PCT:
        if stop_dist <= 0:
            return 0.0, "Zero stop-loss distance for fixed risk sizing."
        risk_amt = equity * (sizing.risk_per_trade_pct / 100.0)
        raw_qty = risk_amt / (stop_dist * constraints.contract_multiplier)
    else:  # VOLATILITY_ADJUSTED
        if atr_value is None or atr_value <= 0:
            return 0.0, "ATR unavailable for volatility-adjusted sizing."
        atr_pct = (atr_value / entry_price) * 100.0
        vol_scale = min(1.0, sizing.target_volatility_pct / max(atr_pct, 1e-6))
        if stop_dist <= 0:
            return 0.0, "Zero stop-loss distance for volatility-adjusted sizing."
        risk_amt = equity * (sizing.risk_per_trade_pct / 100.0) * vol_scale
        raw_qty = risk_amt / (stop_dist * constraints.contract_multiplier)

    # Cap by available buying power / margin
    max_affordable = (equity * constraints.leverage * 0.98) / (
        entry_price * constraints.contract_multiplier
    )
    raw_qty = min(raw_qty, max_affordable)

    # Round down to lot_size and quantity_precision
    steps = math.floor(raw_qty / constraints.lot_size)
    qty = round(steps * constraints.lot_size, constraints.quantity_precision)
    if qty < constraints.min_quantity or qty <= 0:
        return 0.0, (
            f"Computed quantity {qty} is below minimum {constraints.min_quantity} "
            f"(or insufficient equity/margin)."
        )
    return qty, None


def try_fill_entry_on_bar(
    intent: SimulatedOrderIntent,
    bar: OHLCVBar,
) -> tuple[float | None, bool, str]:
    """Determine if a pending order fills on `bar`. Returns (raw_fill_px, is_maker, reason)."""
    otype = intent.order_type
    if otype == OrderType.MARKET:
        return bar.open, False, "market_next_bar_open"

    if otype == OrderType.LIMIT:
        if intent.limit_price is None:
            return None, True, "missing_limit_price"
        lp = intent.limit_price
        if intent.side == OrderSide.BUY and bar.low <= lp:
            return min(bar.open, lp), True, "limit_fill"
        if intent.side == OrderSide.SELL and bar.high >= lp:
            return max(bar.open, lp), True, "limit_fill"
        return None, True, "limit_not_reached"

    if otype == OrderType.STOP:
        if intent.stop_price is None:
            return None, False, "missing_stop_price"
        sp = intent.stop_price
        if intent.side == OrderSide.BUY and bar.high >= sp:
            return max(bar.open, sp), False, "stop_triggered"
        if intent.side == OrderSide.SELL and bar.low <= sp:
            return min(bar.open, sp), False, "stop_triggered"
        return None, False, "stop_not_triggered"

    # STOP_LIMIT
    if intent.stop_price is None or intent.limit_price is None:
        return None, True, "missing_stop_or_limit_price"
    sp = intent.stop_price
    lp = intent.limit_price
    if intent.side == OrderSide.BUY:
        if bar.high >= sp and bar.low <= lp:
            raw_px = max(bar.open, sp)
            if raw_px <= lp:
                return raw_px, False, "stop_limit_filled"
    else:
        if bar.low <= sp and bar.high >= lp:
            raw_px = min(bar.open, sp)
            if raw_px >= lp:
                return raw_px, False, "stop_limit_filled"
    return None, False, "stop_limit_not_filled"
