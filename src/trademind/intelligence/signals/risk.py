"""Asset-class-aware position sizing and portfolio risk management engine."""

from __future__ import annotations

from trademind.core.exceptions import RiskLimitExceededError
from trademind.core.models import AssetClass, MarketRegime
from trademind.intelligence.signals.schemas import (
    InstrumentSpec,
    PortfolioState,
    PositionSizingResult,
    RiskPolicy,
)
from trademind.intelligence.strategy.schemas import TradeDecision


class RiskManagementEngine:
    """Enforces risk limits, volatility scaling, margin/liquidation checks, and sizing."""

    def __init__(self, policy: RiskPolicy | None = None) -> None:
        self.policy = policy or RiskPolicy()

    def calculate_position_size(
        self,
        *,
        direction: TradeDecision,
        entry_price: float,
        stop_loss: float,
        spec: InstrumentSpec,
        portfolio: PortfolioState,
        regime: MarketRegime = MarketRegime.UNKNOWN,
        atr_value: float | None = None,
        correlated_symbols: list[str] | None = None,
    ) -> PositionSizingResult:
        """Compute friction-adjusted, asset-aware position size and check all risk limits."""
        rejections: list[str] = []
        warnings: list[str] = []

        if direction == TradeDecision.NO_TRADE:
            return PositionSizingResult(
                approved=False,
                rejection_reasons=["Direction is NO_TRADE."],
            )
        if entry_price <= 0 or stop_loss <= 0:
            raise RiskLimitExceededError(
                "Entry price and stop-loss must be positive.",
                context={"entry": entry_price, "stop_loss": stop_loss},
            )
        if direction == TradeDecision.LONG and stop_loss >= entry_price:
            rejections.append("LONG stop_loss must be strictly below entry_price.")
        if direction == TradeDecision.SHORT and stop_loss <= entry_price:
            rejections.append("SHORT stop_loss must be strictly above entry_price.")

        # Portfolio circuit breakers
        if portfolio.daily_pnl_pct <= -self.policy.max_daily_loss_pct:
            rejections.append(
                f"Daily loss limit reached ({portfolio.daily_pnl_pct:.2f}% <= "
                f"-{self.policy.max_daily_loss_pct:.2f}%)."
            )
        if portfolio.current_drawdown_pct >= self.policy.max_drawdown_pct:
            rejections.append(
                f"Max drawdown reached ({portfolio.current_drawdown_pct:.2f}% >= "
                f"{self.policy.max_drawdown_pct:.2f}%)."
            )

        # Correlated exposure check
        if correlated_symbols:
            active_corr = sum(1 for s in portfolio.open_symbols if s in correlated_symbols)
            if active_corr >= self.policy.max_correlated_positions:
                rejections.append(
                    f"Correlated exposure limit reached ({active_corr} open correlated positions)."
                )

        if rejections:
            return PositionSizingResult(approved=False, rejection_reasons=rejections)

        # Volatility-adjusted scaling
        vol_scale = 1.0
        if regime == MarketRegime.HIGH_VOLATILITY:
            vol_scale = 0.5
            warnings.append("Position size halved (0.5x) due to HIGH_VOLATILITY regime.")
        elif atr_value is not None and entry_price > 0:
            atr_pct = (atr_value / entry_price) * 100.0
            if atr_pct >= self.policy.volatility_high_atr_pct:
                vol_scale = 0.5
                warnings.append(
                    f"Position size halved (0.5x) because ATR% ({atr_pct:.2f}%) >= "
                    f"{self.policy.volatility_high_atr_pct:.2f}%."
                )

        # Available risk budget (respecting max_portfolio_risk_pct)
        remaining_port_risk_pct = max(
            0.0, self.policy.max_portfolio_risk_pct - portfolio.open_risk_pct
        )
        effective_risk_pct = (
            min(self.policy.max_risk_per_trade_pct, remaining_port_risk_pct) * vol_scale
        )
        if effective_risk_pct <= 0:
            return PositionSizingResult(
                approved=False,
                rejection_reasons=["Portfolio open risk budget exhausted."],
            )

        risk_amount = portfolio.account_equity * (effective_risk_pct / 100.0)
        stop_dist = abs(entry_price - stop_loss)
        friction_rate = 2.0 * (spec.fee_bps_per_side + spec.slippage_bps_per_side) / 10_000.0

        # Asset-class-specific sizing
        if spec.asset_class == AssetClass.FOREX and spec.pip_size and spec.pip_value_per_lot:
            stop_pips = stop_dist / spec.pip_size
            friction_per_lot = entry_price * spec.lot_units * friction_rate
            risk_per_lot = (stop_pips * spec.pip_value_per_lot) + friction_per_lot
            raw_size = risk_amount / risk_per_lot
            size_unit = "lots"
            notional = raw_size * spec.lot_units * entry_price
        else:
            unit_mult = spec.contract_multiplier
            friction_per_unit = entry_price * unit_mult * friction_rate
            risk_per_unit = (stop_dist * unit_mult) + friction_per_unit
            raw_size = risk_amount / risk_per_unit
            size_unit = "contracts" if spec.contract_multiplier > 1.0 else "units"
            notional = raw_size * unit_mult * entry_price

        # Cap by maximum exposure limit
        max_total_notional = portfolio.account_equity * (self.policy.max_exposure_pct / 100.0)
        available_notional = max(0.0, max_total_notional - portfolio.open_notional_value)
        if available_notional <= 0:
            return PositionSizingResult(
                approved=False,
                rejection_reasons=["Maximum portfolio exposure limit reached."],
            )
        if notional > available_notional:
            scale_down = available_notional / notional
            raw_size *= scale_down
            notional = available_notional
            risk_amount *= scale_down
            warnings.append("Position size capped by max_exposure_pct.")

        margin_req = notional / spec.leverage
        est_friction = notional * friction_rate

        liq_price: float | None = None
        if spec.leverage > 1.0:
            liq_move = max(0.0, (1.0 / spec.leverage) - spec.maintenance_margin_rate)
            if direction == TradeDecision.LONG:
                liq_price = round(entry_price * (1.0 - liq_move), 6)
                if liq_price >= stop_loss:
                    warnings.append(
                        f"Liquidation risk: est. liquidation ({liq_price}) "
                        f"is tighter than stop ({stop_loss})!"
                    )
            else:
                liq_price = round(entry_price * (1.0 + liq_move), 6)
                if liq_price <= stop_loss:
                    warnings.append(
                        f"Liquidation risk: est. liquidation ({liq_price}) "
                        f"is tighter than stop ({stop_loss})!"
                    )

        return PositionSizingResult(
            approved=True,
            position_size=round(raw_size, 6),
            size_unit=size_unit,
            risk_amount=round(risk_amount, 2),
            notional_value=round(notional, 2),
            margin_required=round(margin_req, 2),
            estimated_fees_and_slippage=round(est_friction, 2),
            estimated_liquidation_price=liq_price,
            volatility_scale_factor=vol_scale,
            warnings=warnings,
        )
