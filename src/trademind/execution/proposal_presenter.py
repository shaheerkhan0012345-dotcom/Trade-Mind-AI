"""Phase 16.2 detailed trade proposal builder, market-spec validator, and renderer."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.exceptions import OrderValidationError
from trademind.core.models import AssetClass
from trademind.intelligence.market_data.markets import detect_market_session
from trademind.intelligence.signals.risk import RiskManagementEngine
from trademind.intelligence.signals.schemas import (
    InstrumentSpec,
    PortfolioState,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision


class MarketContractSpec(BaseModel):
    """Market-specific contract, tick, and precision specifications."""

    symbol: str
    market: AssetClass
    unit: str
    tick_size: float = Field(gt=0.0)
    quantity_step: float = Field(gt=0.0)
    min_order_size: float = Field(gt=0.0)
    contract_multiplier: float = Field(default=1.0, gt=0.0)
    lot_units: float = Field(default=1.0, gt=0.0)
    pip_size: float | None = None
    pip_value_per_lot: float | None = None
    leverage: float = Field(default=1.0, ge=1.0)
    unsupported_reason: str | None = None


def get_market_contract_spec(symbol: str, market: AssetClass) -> MarketContractSpec:
    """Return market-specific contract/precision rules for all 5 asset classes."""
    clean = symbol.strip().upper()
    if market == AssetClass.CRYPTO:
        return MarketContractSpec(
            symbol=clean,
            market=market,
            unit="units",
            tick_size=0.01,
            quantity_step=0.0001,
            min_order_size=0.0001,
            contract_multiplier=1.0,
        )
    if market == AssetClass.FOREX:
        is_jpy = "JPY" in clean
        pip = 0.01 if is_jpy else 0.0001
        return MarketContractSpec(
            symbol=clean,
            market=market,
            unit="lots",
            tick_size=pip,
            quantity_step=0.01,
            min_order_size=0.01,
            lot_units=100_000.0,
            pip_size=pip,
            pip_value_per_lot=10.0,
            leverage=10.0,
        )
    if market == AssetClass.EQUITY:
        return MarketContractSpec(
            symbol=clean,
            market=market,
            unit="shares",
            tick_size=0.01,
            quantity_step=1.0,
            min_order_size=1.0,
            contract_multiplier=1.0,
        )
    if market == AssetClass.INDEX:
        index_specs: dict[str, tuple[float, float]] = {
            "SPY": (1.0, 0.01),
            "QQQ": (1.0, 0.01),
            "ES": (50.0, 0.25),
            "NQ": (20.0, 0.25),
        }
        if clean in index_specs:
            mult, tick = index_specs[clean]
            return MarketContractSpec(
                symbol=clean,
                market=market,
                unit="contracts" if mult > 1.0 else "shares",
                tick_size=tick,
                quantity_step=1.0,
                min_order_size=1.0,
                contract_multiplier=mult,
            )
        return MarketContractSpec(
            symbol=clean,
            market=market,
            unit="contracts",
            tick_size=0.25,
            quantity_step=1.0,
            min_order_size=1.0,
            contract_multiplier=1.0,
            unsupported_reason=(
                f"Benchmark cash index '{clean}' is non-tradable directly; "
                "use a supported index ETF/futures contract (e.g. SPY, QQQ, ES, NQ)."
            ),
        )
    # AssetClass.COMMODITY
    comm_specs: dict[str, tuple[float, float, str]] = {
        "GC": (100.0, 0.1, "contracts"),
        "SI": (5000.0, 0.005, "contracts"),
        "CL": (1000.0, 0.01, "contracts"),
        "NG": (10000.0, 0.001, "contracts"),
    }
    if clean in comm_specs:
        mult, tick, unit = comm_specs[clean]
        return MarketContractSpec(
            symbol=clean,
            market=market,
            unit=unit,
            tick_size=tick,
            quantity_step=1.0,
            min_order_size=1.0,
            contract_multiplier=mult,
        )
    return MarketContractSpec(
        symbol=clean,
        market=market,
        unit="contracts",
        tick_size=0.01,
        quantity_step=1.0,
        min_order_size=1.0,
        contract_multiplier=1.0,
        unsupported_reason=f"Unsupported commodity contract '{clean}': missing multiplier spec.",
    )


def _round_to_step(value: float, step: float, *, floor: bool = False) -> float:
    if step <= 0:
        return value
    ratio = value / step
    snapped = math.floor(ratio + 1e-9) * step if floor else round(ratio) * step
    return round(snapped, 8)


class ProposalIdentification(BaseModel):
    signal_id: str
    market_category: str
    instrument: str
    direction: str
    strategy: str
    timeframe: str
    created_at: datetime
    expires_at: datetime


class ProposalMarketInfo(BaseModel):
    reference_price: float
    current_price: float | None = None
    data_timestamp: datetime
    data_freshness: str
    market_status: str


class ProposalTradeParams(BaseModel):
    entry_price: float
    entry_range: list[float] | None = None
    stop_loss: float
    take_profit_levels: list[float]
    order_type: str = "MARKET"
    proposed_position_size: float
    quantity: float
    units: str
    leverage: float | None = None


class ProposalRiskDetails(BaseModel):
    account_balance: float
    available_balance: float
    risk_percentage: float
    estimated_max_loss: float
    estimated_fees: float
    estimated_slippage: float
    risk_reward_ratio: float
    exposure_after_trade_pct: float


class ProposalEvidence(BaseModel):
    supporting_indicators: dict[str, Any] = Field(default_factory=dict)
    market_structure: list[str] = Field(default_factory=list)
    strategy_results: list[dict[str, Any]] = Field(default_factory=list)
    relevant_news: list[str] = Field(default_factory=list)
    economic_events: list[str] = Field(default_factory=list)
    invalidation_conditions: list[str] = Field(default_factory=list)


class DetailedTradeProposal(BaseModel):
    """Complete evidence-based Phase 16.2 trade proposal awaiting manual review."""

    identification: ProposalIdentification
    market_information: ProposalMarketInfo
    trade_parameters: ProposalTradeParams
    risk: ProposalRiskDetails
    evidence: ProposalEvidence
    warnings: list[str] = Field(default_factory=list)
    status: str = "PENDING REVIEW"
    approval_boundary_note: str = (
        "Proposal is AWAITING REVIEW. It is not approved or executed automatically. "
        "All risk, fee, slippage, and target values are estimates, not guaranteed outcomes."
    )


class TradeProposalBuilder:
    """Builds and validates market-specific DetailedTradeProposal via RiskManagementEngine."""

    def __init__(self, risk_engine: RiskManagementEngine | None = None) -> None:
        self._risk = risk_engine or RiskManagementEngine()

    def build(
        self,
        signal: StructuredTradeSignal,
        *,
        reference_price: float,
        current_price: float | None = None,
        data_freshness: str = "fresh_verified",
        account_balance: float | None,
        available_balance: float | None,
        open_notional_value: float = 0.0,
        fee_bps_per_side: float | None = 5.0,
        slippage_bps_per_side: float | None = 3.0,
        order_type: str = "MARKET",
        indicators: dict[str, Any] | None = None,
        market_structure: list[str] | None = None,
        strategy_results: list[dict[str, Any]] | None = None,
        economic_events: list[str] | None = None,
        atr_value: float | None = None,
        contract_spec: MarketContractSpec | None = None,
        now: datetime | None = None,
    ) -> DetailedTradeProposal:
        """Validate all inputs, calculate sizing via RiskManagementEngine, and build proposal."""
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)

        if signal.direction == TradeDecision.NO_TRADE:
            raise OrderValidationError(
                "NO_TRADE signal cannot produce an executable trade proposal.",
                context={"signal_id": signal.signal_id},
            )
        if account_balance is None or available_balance is None:
            raise OrderValidationError(
                "Account balance and available balance are required; unavailable account data.",
                context={"signal_id": signal.signal_id},
            )
        if account_balance <= 0 or available_balance <= 0:
            raise OrderValidationError(
                "Account balance and available balance must be positive.",
                context={
                    "account_balance": account_balance,
                    "available_balance": available_balance,
                },
            )
        if fee_bps_per_side is None or slippage_bps_per_side is None:
            raise OrderValidationError(
                "Fee and slippage assumptions must be provided (not None).",
                context={"signal_id": signal.signal_id},
            )
        if fee_bps_per_side < 0 or slippage_bps_per_side < 0:
            raise OrderValidationError("Fee and slippage bps cannot be negative.")

        if (
            signal.entry_price is None
            or signal.stop_loss is None
            or signal.take_profit_1 is None
            or reference_price <= 0
        ):
            raise OrderValidationError(
                "Signal is missing required entry, stop-loss, or take-profit levels.",
                context={"signal_id": signal.signal_id},
            )

        spec = contract_spec or get_market_contract_spec(signal.asset, signal.market_type)
        if spec.unsupported_reason:
            raise OrderValidationError(
                spec.unsupported_reason,
                context={"symbol": signal.asset, "market": signal.market_type.value},
            )

        entry = _round_to_step(signal.entry_price, spec.tick_size)
        stop = _round_to_step(signal.stop_loss, spec.tick_size)
        tps = [
            _round_to_step(tp, spec.tick_size)
            for tp in (signal.take_profit_1, signal.take_profit_2, signal.take_profit_3)
            if tp is not None
        ]

        if signal.direction == TradeDecision.LONG:
            if stop >= entry or any(tp <= entry for tp in tps):
                raise OrderValidationError(
                    "Invalid LONG price levels: require stop_loss < entry < take_profit.",
                    context={"entry": entry, "stop_loss": stop, "tps": tps},
                )
        else:
            if stop <= entry or any(tp >= entry for tp in tps):
                raise OrderValidationError(
                    "Invalid SHORT price levels: require take_profit < entry < stop_loss.",
                    context={"entry": entry, "stop_loss": stop, "tps": tps},
                )

        inst_spec = InstrumentSpec(
            symbol=signal.asset,
            asset_class=signal.market_type,
            contract_multiplier=spec.contract_multiplier,
            pip_size=spec.pip_size,
            pip_value_per_lot=spec.pip_value_per_lot,
            lot_units=spec.lot_units,
            fee_bps_per_side=fee_bps_per_side,
            slippage_bps_per_side=slippage_bps_per_side,
            leverage=spec.leverage,
        )
        portfolio = PortfolioState(
            account_equity=account_balance,
            open_notional_value=open_notional_value,
        )
        sizing = self._risk.calculate_position_size(
            direction=signal.direction,
            entry_price=entry,
            stop_loss=stop,
            spec=inst_spec,
            portfolio=portfolio,
            atr_value=atr_value,
        )
        if not sizing.approved:
            raise OrderValidationError(
                "RiskManagementEngine rejected proposal: " + "; ".join(sizing.rejection_reasons),
                context={"signal_id": signal.signal_id},
            )

        rounded_qty = _round_to_step(sizing.position_size, spec.quantity_step, floor=True)
        if rounded_qty < spec.min_order_size or rounded_qty <= 0:
            raise OrderValidationError(
                f"Rounded quantity ({rounded_qty} {spec.unit}) is below minimum order size "
                f"({spec.min_order_size} {spec.unit}).",
                context={"signal_id": signal.signal_id, "rounded_qty": rounded_qty},
            )

        notional_unit = (
            spec.lot_units if spec.market == AssetClass.FOREX else spec.contract_multiplier
        )
        notional = rounded_qty * notional_unit * entry
        margin_required = notional / spec.leverage
        if margin_required > available_balance:
            raise OrderValidationError(
                f"Insufficient available balance: required={margin_required:.2f}, "
                f"available={available_balance:.2f}.",
                context={"signal_id": signal.signal_id},
            )

        est_fees = round(notional * (fee_bps_per_side / 10_000.0) * 2.0, 4)
        est_slip = round(notional * (slippage_bps_per_side / 10_000.0) * 2.0, 4)
        rr = round(abs(tps[0] - entry) / abs(entry - stop), 2)
        risk_pct = round((sizing.risk_amount / account_balance) * 100.0, 4)
        exposure_after = round(((open_notional_value + notional) / account_balance) * 100.0, 2)

        warnings = (
            list(sizing.warnings) + list(signal.risk_warnings) + list(signal.data_limitations)
        )
        if "stale" in data_freshness.lower():
            warnings.append(f"Data freshness is '{data_freshness}'; review before approving.")
        if economic_events:
            warnings.append(f"{len(economic_events)} upcoming economic event warning(s) noted.")

        session = detect_market_session(signal.market_type, ref_now)
        direction_label = "BUY" if signal.direction == TradeDecision.LONG else "SELL"

        return DetailedTradeProposal(
            identification=ProposalIdentification(
                signal_id=signal.signal_id,
                market_category=signal.market_type.value,
                instrument=signal.asset,
                direction=direction_label,
                strategy=signal.strategy_name or "unspecified",
                timeframe=signal.timeframe.value,
                created_at=ref_now,
                expires_at=signal.signal_expiry,
            ),
            market_information=ProposalMarketInfo(
                reference_price=reference_price,
                current_price=current_price,
                data_timestamp=signal.data_timestamp,
                data_freshness=data_freshness,
                market_status=session,
            ),
            trade_parameters=ProposalTradeParams(
                entry_price=entry,
                entry_range=list(signal.entry_zone) if signal.entry_zone else None,
                stop_loss=stop,
                take_profit_levels=tps,
                order_type=order_type,
                proposed_position_size=rounded_qty,
                quantity=rounded_qty,
                units=spec.unit,
                leverage=spec.leverage if spec.leverage > 1.0 else None,
            ),
            risk=ProposalRiskDetails(
                account_balance=account_balance,
                available_balance=available_balance,
                risk_percentage=risk_pct,
                estimated_max_loss=sizing.risk_amount,
                estimated_fees=est_fees,
                estimated_slippage=est_slip,
                risk_reward_ratio=rr,
                exposure_after_trade_pct=exposure_after,
            ),
            evidence=ProposalEvidence(
                supporting_indicators=indicators or {},
                market_structure=market_structure or list(signal.supporting_technical_evidence),
                strategy_results=strategy_results or [],
                relevant_news=list(signal.supporting_news_evidence),
                economic_events=economic_events or [],
                invalidation_conditions=list(signal.invalidation_conditions),
            ),
            warnings=list(dict.fromkeys(warnings)),
        )


def render_trade_proposal(proposal: DetailedTradeProposal) -> str:
    """Render a DetailedTradeProposal into a clear conversational review block."""
    ident = proposal.identification
    mkt = proposal.market_information
    tp = proposal.trade_parameters
    rsk = proposal.risk
    ev = proposal.evidence

    lines = [
        "TRADE PROPOSAL",
        "",
        f"Signal: {ident.signal_id}",
        f"Market: {ident.market_category}",
        f"Instrument: {ident.instrument}",
        f"Direction: {ident.direction}",
        f"Strategy: {ident.strategy}",
        f"Timeframe: {ident.timeframe}",
        "",
        f"Reference price: {mkt.reference_price} (timestamp: {mkt.data_timestamp.isoformat()}, "
        f"freshness: {mkt.data_freshness})",
        f"Entry: {tp.entry_price}",
        f"Stop loss: {tp.stop_loss}",
        f"Take profit: {', '.join(str(x) for x in tp.take_profit_levels)}",
        f"Position size: {tp.quantity} {tp.units} ({tp.order_type})",
        "",
        f"Estimated risk: ${rsk.estimated_max_loss:,.2f} ({rsk.risk_percentage:.2f}% of "
        f"${rsk.account_balance:,.2f})",
        f"Estimated fees / slippage: ${rsk.estimated_fees:,.2f} / ${rsk.estimated_slippage:,.2f}",
        f"Risk/reward: {rsk.risk_reward_ratio}",
        f"Exposure after trade: {rsk.exposure_after_trade_pct:.2f}%",
        "",
        "Reasoning:",
    ]
    for item in ev.market_structure[:5]:
        lines.append(f"- {item}")
    for item in ev.invalidation_conditions[:3]:
        lines.append(f"- Invalidation: {item}")
    for w in proposal.warnings:
        lines.append(f"- Warning: {w}")
    lines.extend(["", f"Status: {proposal.status}", proposal.approval_boundary_note])
    return "\n".join(lines)


def render_stored_proposal(proposal: Any) -> str:
    """Render a persisted SignalReviewProposal as a readable TRADE PROPOSAL block."""
    po = proposal.proposed_order
    direction_label = "BUY" if proposal.direction == TradeDecision.LONG else "SELL"
    tps = [tp for tp in (po.take_profit_1, po.take_profit_2, po.take_profit_3) if tp is not None]
    risk_pct = (
        round((po.max_estimated_loss / proposal.account_equity) * 100.0, 2)
        if proposal.account_equity > 0
        else 0.0
    )
    lines = [
        "TRADE PROPOSAL",
        "",
        f"Signal: {proposal.signal_id}",
        f"Market: {proposal.market.value}",
        f"Instrument: {proposal.instrument}",
        f"Direction: {direction_label}",
        f"Strategy: {proposal.strategy}",
        f"Timeframe: {proposal.timeframe.value}",
        "",
        f"Reference price: {proposal.current_reference_price} "
        f"(timestamp: {proposal.signal_timestamp.isoformat()}, "
        f"freshness: {proposal.data_freshness})",
        f"Entry: {po.entry_price}",
        f"Stop loss: {po.stop_loss}",
        f"Take profit: {', '.join(str(x) for x in tps)}",
        f"Position size: {po.position_size}",
        "",
        f"Estimated risk: ${po.max_estimated_loss:,.2f} ({risk_pct:.2f}% of "
        f"${proposal.account_equity:,.2f})",
        f"Estimated fees / slippage: ${proposal.estimated_fees:,.2f} / "
        f"${proposal.estimated_slippage:,.2f}",
        f"Risk/reward: {po.risk_reward_ratio}",
        "",
        "Reasoning:",
    ]
    for ev in proposal.supporting_evidence[:5]:
        lines.append(f"- {ev}")
    for nr in proposal.news_risks[:3]:
        lines.append(f"- News/Event risk: {nr}")
    lines.extend(
        [
            "",
            f"Status: {proposal.state.value.replace('_', ' ')}",
            proposal.estimate_disclaimer,
        ]
    )
    return "\n".join(lines)
