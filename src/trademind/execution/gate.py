"""Phase 16.4 central pre-execution validation gate."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.config import Settings, get_settings
from trademind.core.exceptions import (
    LiveExecutionUnauthorizedError,
    OrderValidationError,
    TradeMindError,
)
from trademind.core.models import OrderType
from trademind.execution.approval import (
    ApprovalWorkflowStore,
    ReviewLifecycleState,
    SignalReviewProposal,
)
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.execution.proposal_presenter import get_market_contract_spec
from trademind.intelligence.market_data.markets import detect_market_session
from trademind.intelligence.signals.risk import RiskManagementEngine
from trademind.intelligence.signals.schemas import PortfolioState
from trademind.intelligence.strategy.schemas import TradeDecision


class ExecutionGateReport(BaseModel):
    """Structured outcome of the central ExecutionGate."""

    allowed: bool
    signal_id: str
    execution_mode: str
    checks_passed: list[str] = Field(default_factory=list)
    failure_reason: str | None = None
    proposal: SignalReviewProposal | None = None
    permitted_position_size: float = 0.0
    requires_fresh_approval: bool = False


class ExecutionGate:
    """Central fail-closed pre-execution gate before any execution adapter."""

    SUPPORTED_ORDER_TYPES: frozenset[OrderType] = frozenset({OrderType.MARKET, OrderType.LIMIT})

    def __init__(
        self,
        store: ApprovalWorkflowStore,
        *,
        risk_engine: RiskManagementEngine | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._store = store
        self._risk = risk_engine or RiskManagementEngine()
        self._settings = settings or get_settings()

    def validate(
        self,
        signal_id: str,
        *,
        paper_engine: PaperTradingEngine,
        current_price: float,
        market_data_timestamp: datetime | None,
        data_is_fresh: bool = True,
        max_data_age_seconds: float = 300.0,
        max_price_drift_pct: float = 5.0,
        order_type: OrderType = OrderType.MARKET,
        execution_mode: str = "paper",
        require_market_open: bool = False,
        atr_value: float | None = None,
        now: datetime | None = None,
    ) -> ExecutionGateReport:
        """Run all signal, market, risk, and execution checks without submitting any order."""
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        passed: list[str] = []

        # 1. Execution mode & order type checks
        if execution_mode == "live":
            if (
                self._settings.execution.mode != "live"
                or not self._settings.execution.live_trading_enabled
            ):
                raise LiveExecutionUnauthorizedError(
                    "Live execution blocked: TRADEMIND_EXECUTION__MODE=paper and "
                    "TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false."
                )
        elif execution_mode not in ("paper", "sandbox"):
            raise OrderValidationError(
                f"Unsupported execution mode: {execution_mode!r}.",
                context={"signal_id": signal_id},
            )
        passed.append("execution_mode_verified")

        if order_type not in self.SUPPORTED_ORDER_TYPES:
            raise OrderValidationError(
                f"Unsupported order type: {order_type.value}.",
                context={"signal_id": signal_id},
            )
        passed.append("order_type_supported")

        prop = self._store.get(signal_id)
        if prop is None:
            raise OrderValidationError(
                "Signal proposal not found.", context={"signal_id": signal_id}
            )

        # 2. Instrument contract support & market open check
        spec = get_market_contract_spec(prop.instrument, prop.market)
        if spec.unsupported_reason:
            raise OrderValidationError(
                spec.unsupported_reason,
                context={"signal_id": signal_id, "instrument": prop.instrument},
            )
        passed.append("instrument_supported")

        if require_market_open:
            session = detect_market_session(prop.market, ref_now)
            if session in ("weekend_closed", "after_hours_or_closed"):
                raise OrderValidationError(
                    f"Market {prop.market.value} is currently closed ({session}).",
                    context={"signal_id": signal_id, "session": session},
                )
            passed.append("market_open")

        # 3. Conflicting open position check (opposite side on same symbol)
        p_rep = paper_engine.portfolio_report()
        desired_side = "LONG" if prop.direction == TradeDecision.LONG else "SHORT"
        for open_pos in p_rep.open_positions:
            if open_pos.symbol == prop.instrument and open_pos.side.value.upper() != desired_side:
                raise OrderValidationError(
                    f"Conflicting open {open_pos.side.value} position exists "
                    f"for {prop.instrument}.",
                    context={"signal_id": signal_id, "symbol": prop.instrument},
                )
        passed.append("no_conflicting_positions")

        # 4. Core pre-execution validation (expiry, hash, freshness, drift, risk, balance)
        portfolio = PortfolioState(
            account_equity=p_rep.total_equity,
            current_drawdown_pct=p_rep.max_drawdown_pct,
            open_notional_value=p_rep.exposure_value,
            open_symbols=[p.symbol for p in p_rep.open_positions],
        )
        validated_prop, permitted_size = self._store.validate_pre_execution(
            signal_id,
            current_price=current_price,
            market_data_timestamp=market_data_timestamp,
            portfolio=portfolio,
            available_buying_power=p_rep.available_cash,
            data_is_fresh=data_is_fresh,
            max_data_age_seconds=max_data_age_seconds,
            max_price_drift_pct=max_price_drift_pct,
            atr_value=atr_value,
            risk_engine=self._risk,
            already_executed=signal_id in paper_engine._executed_signal_ids,
            now=ref_now,
        )
        passed.extend(
            [
                "signal_approved_and_unexpired",
                "proposal_hash_verified",
                "market_data_fresh",
                "price_drift_within_bounds",
                "risk_and_balance_verified",
            ]
        )

        return ExecutionGateReport(
            allowed=True,
            signal_id=signal_id,
            execution_mode=execution_mode,
            checks_passed=passed,
            proposal=validated_prop,
            permitted_position_size=permitted_size,
        )

    def execute_paper(
        self,
        signal_id: str,
        *,
        paper_engine: PaperTradingEngine,
        current_price: float,
        market_data_timestamp: datetime | None,
        data_is_fresh: bool = True,
        max_data_age_seconds: float = 300.0,
        max_price_drift_pct: float = 5.0,
        require_market_open: bool = False,
        atr_value: float | None = None,
        now: datetime | None = None,
    ) -> ExecutionGateReport:
        """Validate through ExecutionGate and route ONLY to simulated PaperTradingEngine."""
        try:
            rep = self.validate(
                signal_id,
                paper_engine=paper_engine,
                current_price=current_price,
                market_data_timestamp=market_data_timestamp,
                data_is_fresh=data_is_fresh,
                max_data_age_seconds=max_data_age_seconds,
                max_price_drift_pct=max_price_drift_pct,
                execution_mode="paper",
                require_market_open=require_market_open,
                atr_value=atr_value,
                now=now,
            )
        except TradeMindError as exc:
            prop_after = self._store.get(signal_id)
            needs_fresh = (
                prop_after is not None and prop_after.state == ReviewLifecycleState.INVALIDATED
            )
            return ExecutionGateReport(
                allowed=False,
                signal_id=signal_id,
                execution_mode="paper",
                failure_reason=str(exc),
                proposal=prop_after,
                requires_fresh_approval=needs_fresh,
            )

        updated = self._store.execute_approved(
            signal_id,
            paper_engine=paper_engine,
            current_price=current_price,
            market_data_timestamp=market_data_timestamp,
            data_is_fresh=data_is_fresh,
            max_data_age_seconds=max_data_age_seconds,
            atr_value=atr_value,
            settings=self._settings,
            risk_engine=self._risk,
            now=now,
        )
        rep.proposal = updated
        return rep


def safe_gate_summary(report: ExecutionGateReport) -> dict[str, Any]:
    """Serialize ExecutionGateReport safely for tool/CLI callers."""
    return report.model_dump(mode="json")
