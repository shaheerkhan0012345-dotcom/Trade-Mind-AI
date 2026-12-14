"""Manual signal review, explicit approval workflow, and pre-execution safety gates."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from trademind.core.config import Settings, get_settings
from trademind.core.exceptions import (
    BrokerAdapterError,
    LiveExecutionUnauthorizedError,
    OrderValidationError,
    PaperTradingError,
)
from trademind.core.models import AssetClass, OrderSide, Timeframe
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.intelligence.signals.risk import RiskManagementEngine
from trademind.intelligence.signals.schemas import (
    InstrumentSpec,
    PortfolioState,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision


class ReviewLifecycleState(StrEnum):
    ANALYZED = "ANALYZED"
    SIGNAL_GENERATED = "SIGNAL_GENERATED"
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXECUTION_REQUESTED = "EXECUTION_REQUESTED"
    EXECUTED = "EXECUTED"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    INVALIDATED = "INVALIDATED"


_VALID_TRANSITIONS: dict[ReviewLifecycleState, set[ReviewLifecycleState]] = {
    ReviewLifecycleState.ANALYZED: {ReviewLifecycleState.SIGNAL_GENERATED},
    ReviewLifecycleState.SIGNAL_GENERATED: {
        ReviewLifecycleState.PENDING_REVIEW,
        ReviewLifecycleState.INVALIDATED,
    },
    ReviewLifecycleState.PENDING_REVIEW: {
        ReviewLifecycleState.APPROVED,
        ReviewLifecycleState.REJECTED,
        ReviewLifecycleState.EXPIRED,
        ReviewLifecycleState.CANCELLED,
        ReviewLifecycleState.INVALIDATED,
    },
    ReviewLifecycleState.APPROVED: {
        ReviewLifecycleState.EXECUTION_REQUESTED,
        ReviewLifecycleState.EXPIRED,
        ReviewLifecycleState.CANCELLED,
        ReviewLifecycleState.INVALIDATED,
    },
    ReviewLifecycleState.EXECUTION_REQUESTED: {
        ReviewLifecycleState.EXECUTED,
        ReviewLifecycleState.FAILED,
        ReviewLifecycleState.INVALIDATED,
    },
    ReviewLifecycleState.REJECTED: set(),
    ReviewLifecycleState.EXECUTED: set(),
    ReviewLifecycleState.FAILED: set(),
    ReviewLifecycleState.EXPIRED: set(),
    ReviewLifecycleState.CANCELLED: set(),
    ReviewLifecycleState.INVALIDATED: set(),
}


class ProposedOrderParams(BaseModel):
    """Exact proposed order parameters locked at proposal creation."""

    symbol: str
    market: AssetClass
    direction: TradeDecision
    entry_price: float
    stop_loss: float
    take_profit_1: float
    take_profit_2: float | None = None
    take_profit_3: float | None = None
    position_size: float
    risk_reward_ratio: float
    max_estimated_loss: float


class SignalReviewProposal(BaseModel):
    """Persisted trade proposal awaiting explicit user approval."""

    signal_id: str
    market: AssetClass
    instrument: str
    timeframe: Timeframe
    direction: TradeDecision
    signal_timestamp: datetime
    current_reference_price: float
    proposed_order: ProposedOrderParams
    order_params_hash: str
    account_equity: float
    available_balance: float
    estimated_fees: float
    estimated_slippage: float
    strategy: str
    supporting_evidence: list[str] = Field(default_factory=list)
    data_freshness: str
    news_risks: list[str] = Field(default_factory=list)
    estimate_disclaimer: str = (
        "All entry, fee, slippage, and target values are estimates, not guaranteed outcomes."
    )
    created_at: datetime
    expires_at: datetime
    state: ReviewLifecycleState = ReviewLifecycleState.PENDING_REVIEW
    requested_mode: str = "paper"
    decision_at: datetime | None = None
    decision_note: str | None = None
    execution_attempts: int = 0
    execution_result: dict[str, Any] | None = None
    failure_reason: str | None = None


class _ApprovalStoreSnapshot(BaseModel):
    proposals: dict[str, SignalReviewProposal] = Field(default_factory=dict)


def compute_order_params_hash(params: ProposedOrderParams) -> str:
    """Deterministic SHA-256 hash of exact proposed order parameters."""
    canonical = json.dumps(params.model_dump(mode="json"), sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


class ApprovalWorkflowStore:
    """Atomic JSON-backed store for manual signal review & approval lifecycle."""

    def __init__(self, path: str | Path = "data/signal_approvals.json") -> None:
        self._path = Path(path)
        self._proposals: dict[str, SignalReviewProposal] = {}
        if self._path.is_file() or self._path.with_suffix(f"{self._path.suffix}.bak").is_file():
            self._load()

    def _load(self) -> None:
        bak = self._path.with_suffix(f"{self._path.suffix}.bak")
        last_err: Exception | None = None
        for candidate in (self._path, bak):
            if not candidate.is_file():
                continue
            try:
                snap = _ApprovalStoreSnapshot.model_validate_json(
                    candidate.read_text(encoding="utf-8")
                )
                self._proposals = snap.proposals
                return
            except (ValidationError, ValueError) as exc:
                last_err = exc
        raise PaperTradingError(
            "Failed to load signal approvals store.", context={"path": str(self._path)}
        ) from last_err

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        snap = _ApprovalStoreSnapshot(proposals=self._proposals)
        if self._path.exists():
            bak = self._path.with_suffix(f"{self._path.suffix}.bak")
            bak.write_text(self._path.read_text(encoding="utf-8"), encoding="utf-8")
        tmp = self._path.with_suffix(f"{self._path.suffix}.tmp")
        tmp.write_text(snap.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, self._path)

    def _transition(
        self,
        proposal: SignalReviewProposal,
        target: ReviewLifecycleState,
        **updates: Any,
    ) -> SignalReviewProposal:
        allowed = _VALID_TRANSITIONS.get(proposal.state, set())
        if target not in allowed:
            raise OrderValidationError(
                f"Invalid signal review transition: {proposal.state.value} -> {target.value}.",
                context={"signal_id": proposal.signal_id},
            )
        updated = proposal.model_copy(update={"state": target, **updates})
        self._proposals[proposal.signal_id] = updated
        return updated

    def create_proposal(
        self,
        signal: StructuredTradeSignal,
        *,
        reference_price: float,
        account_equity: float,
        available_balance: float,
        data_freshness: str,
        fee_bps: float = 5.0,
        slippage_bps: float = 3.0,
        now: datetime | None = None,
    ) -> SignalReviewProposal:
        """Create a PENDING_REVIEW proposal from a valid LONG/SHORT signal (never NO_TRADE)."""
        if signal.direction == TradeDecision.NO_TRADE:
            raise OrderValidationError(
                "NO_TRADE signals cannot create an executable proposal.",
                context={"signal_id": signal.signal_id},
            )
        if (
            signal.entry_price is None
            or signal.stop_loss is None
            or signal.take_profit_1 is None
            or signal.risk_reward is None
            or signal.position_size <= 0
        ):
            raise OrderValidationError(
                "Signal is missing required entry, stop-loss, take-profit, or size.",
                context={"signal_id": signal.signal_id},
            )
        if signal.signal_id in self._proposals:
            raise OrderValidationError(
                "Duplicate proposal for signal_id.", context={"signal_id": signal.signal_id}
            )

        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        notional = signal.entry_price * signal.position_size
        est_fees = round(notional * (fee_bps / 10_000.0) * 2.0, 4)
        est_slip = round(notional * (slippage_bps / 10_000.0) * 2.0, 4)

        params = ProposedOrderParams(
            symbol=signal.asset,
            market=signal.market_type,
            direction=signal.direction,
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            take_profit_1=signal.take_profit_1,
            take_profit_2=signal.take_profit_2,
            take_profit_3=signal.take_profit_3,
            position_size=signal.position_size,
            risk_reward_ratio=signal.risk_reward,
            max_estimated_loss=signal.risk_amount,
        )
        prop = SignalReviewProposal(
            signal_id=signal.signal_id,
            market=signal.market_type,
            instrument=signal.asset,
            timeframe=signal.timeframe,
            direction=signal.direction,
            signal_timestamp=signal.data_timestamp,
            current_reference_price=reference_price,
            proposed_order=params,
            order_params_hash=compute_order_params_hash(params),
            account_equity=account_equity,
            available_balance=available_balance,
            estimated_fees=est_fees,
            estimated_slippage=est_slip,
            strategy=signal.strategy_name or "unspecified",
            supporting_evidence=list(signal.supporting_technical_evidence),
            data_freshness=data_freshness,
            news_risks=list(signal.supporting_news_evidence),
            created_at=ref_now,
            expires_at=signal.signal_expiry,
            state=ReviewLifecycleState.PENDING_REVIEW,
        )
        self._proposals[prop.signal_id] = prop
        self.save()
        return prop

    def get(self, signal_id: str) -> SignalReviewProposal | None:
        return self._proposals.get(signal_id)

    def list_pending(self, *, now: datetime | None = None) -> list[SignalReviewProposal]:
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        pending: list[SignalReviewProposal] = []
        changed = False
        for sid, prop in list(self._proposals.items()):
            if prop.state == ReviewLifecycleState.PENDING_REVIEW:
                if ref_now > prop.expires_at:
                    self._transition(
                        prop,
                        ReviewLifecycleState.EXPIRED,
                        decision_at=ref_now,
                        failure_reason="Signal expired before user approval.",
                    )
                    changed = True
                else:
                    pending.append(self._proposals[sid])
        if changed:
            self.save()
        return pending

    def list_history(self) -> list[SignalReviewProposal]:
        return sorted(self._proposals.values(), key=lambda p: p.created_at, reverse=True)

    def approve(
        self,
        signal_id: str,
        *,
        expected_params_hash: str | None = None,
        mode: str = "paper",
        now: datetime | None = None,
    ) -> SignalReviewProposal:
        prop = self._proposals.get(signal_id)
        if prop is None:
            raise OrderValidationError(
                "Signal proposal not found.", context={"signal_id": signal_id}
            )
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        if prop.state == ReviewLifecycleState.PENDING_REVIEW and ref_now > prop.expires_at:
            self._transition(
                prop,
                ReviewLifecycleState.EXPIRED,
                decision_at=ref_now,
                failure_reason="Signal expired before approval.",
            )
            self.save()
            raise OrderValidationError("Signal has expired.", context={"signal_id": signal_id})
        if expected_params_hash and expected_params_hash != prop.order_params_hash:
            raise OrderValidationError(
                "Proposed order parameters were modified; fresh confirmation required.",
                context={"signal_id": signal_id},
            )
        updated = self._transition(
            prop,
            ReviewLifecycleState.APPROVED,
            requested_mode=mode,
            decision_at=ref_now,
            decision_note=f"Explicit user approval for {mode} execution.",
        )
        self.save()
        return updated

    def reject(
        self, signal_id: str, *, reason: str = "Rejected by user.", now: datetime | None = None
    ) -> SignalReviewProposal:
        prop = self._proposals.get(signal_id)
        if prop is None:
            raise OrderValidationError(
                "Signal proposal not found.", context={"signal_id": signal_id}
            )
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        updated = self._transition(
            prop,
            ReviewLifecycleState.REJECTED,
            decision_at=ref_now,
            decision_note=reason,
        )
        self.save()
        return updated

    def cancel(
        self, signal_id: str, *, reason: str = "Cancelled by user.", now: datetime | None = None
    ) -> SignalReviewProposal:
        prop = self._proposals.get(signal_id)
        if prop is None:
            raise OrderValidationError(
                "Signal proposal not found.", context={"signal_id": signal_id}
            )
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        updated = self._transition(
            prop,
            ReviewLifecycleState.CANCELLED,
            decision_at=ref_now,
            decision_note=reason,
        )
        self.save()
        return updated

    def validate_pre_execution(
        self,
        signal_id: str,
        *,
        current_price: float,
        market_data_timestamp: datetime | None,
        portfolio: PortfolioState,
        available_buying_power: float,
        data_is_fresh: bool = True,
        max_data_age_seconds: float = 300.0,
        max_price_drift_pct: float = 5.0,
        atr_value: float | None = None,
        risk_engine: RiskManagementEngine | None = None,
        already_executed: bool = False,
        now: datetime | None = None,
    ) -> tuple[SignalReviewProposal, float]:
        """Unified fail-closed pre-execution validation for both paper and sandbox paths."""
        prop = self._proposals.get(signal_id)
        if prop is None:
            raise OrderValidationError(
                "Signal proposal not found.", context={"signal_id": signal_id}
            )
        if prop.state != ReviewLifecycleState.APPROVED:
            raise OrderValidationError(
                f"Signal '{signal_id}' is in state '{prop.state.value}', not APPROVED.",
                context={"signal_id": signal_id, "state": prop.state.value},
            )
        if already_executed:
            raise OrderValidationError(
                "Duplicate execution prevented for signal_id.",
                context={"signal_id": signal_id},
            )

        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)

        # 1. Check expiry
        if ref_now > prop.expires_at:
            self._transition(
                prop,
                ReviewLifecycleState.EXPIRED,
                failure_reason="Signal expired before execution.",
            )
            self.save()
            raise OrderValidationError(
                "Signal expired before execution.", context={"signal_id": signal_id}
            )

        # 2. Check parameter integrity
        if compute_order_params_hash(prop.proposed_order) != prop.order_params_hash:
            self._transition(
                prop,
                ReviewLifecycleState.INVALIDATED,
                failure_reason="Order parameters changed after approval; re-confirm.",
            )
            self.save()
            raise OrderValidationError("Order parameters modified after approval.")

        # 3. Fail-closed market data freshness & timestamp verification
        if not data_is_fresh or market_data_timestamp is None or current_price <= 0:
            self._transition(
                prop,
                ReviewLifecycleState.INVALIDATED,
                failure_reason="Market data timestamp missing, stale, or price invalid.",
            )
            self.save()
            raise OrderValidationError(
                "Market data freshness unverified or stale; approval invalidated."
            )

        ts_utc = (
            market_data_timestamp.astimezone(UTC)
            if market_data_timestamp.tzinfo
            else market_data_timestamp.replace(tzinfo=UTC)
        )
        age_sec = (ref_now - ts_utc).total_seconds()
        if ts_utc > ref_now + timedelta(minutes=2) or age_sec > max_data_age_seconds:
            self._transition(
                prop,
                ReviewLifecycleState.INVALIDATED,
                failure_reason=(
                    f"Market data stale or invalid timestamp (age={age_sec:.1f}s, "
                    f"max={max_data_age_seconds:.1f}s)."
                ),
            )
            self.save()
            raise OrderValidationError(
                "Market data stale or invalid timestamp; approval invalidated."
            )

        # 4. Stop-loss breach & price drift
        po = prop.proposed_order
        sl_breached = (
            (current_price <= po.stop_loss)
            if po.direction == TradeDecision.LONG
            else (current_price >= po.stop_loss)
        )
        drift_pct = abs(current_price - po.entry_price) / po.entry_price * 100.0
        if sl_breached or drift_pct > max_price_drift_pct:
            self._transition(
                prop,
                ReviewLifecycleState.INVALIDATED,
                failure_reason=(
                    f"Market moved materially (current={current_price}, entry={po.entry_price}, "
                    f"drift={drift_pct:.2f}%); fresh confirmation required."
                ),
            )
            self.save()
            raise OrderValidationError("Price moved materially; approval invalidated.")

        # 5. Risk calculation & strict permitted-size enforcement
        re = risk_engine or RiskManagementEngine()
        sizing = re.calculate_position_size(
            direction=po.direction,
            entry_price=current_price,
            stop_loss=po.stop_loss,
            spec=InstrumentSpec(symbol=po.symbol, asset_class=po.market),
            portfolio=portfolio,
            atr_value=atr_value,
        )
        if not sizing.approved:
            reason = "; ".join(sizing.rejection_reasons)
            self._transition(prop, ReviewLifecycleState.FAILED, failure_reason=reason)
            self.save()
            raise PaperTradingError(f"Pre-execution risk check failed: {reason}")

        if po.position_size > sizing.position_size + 1e-9:
            reason = (
                f"Proposed position_size ({po.position_size}) exceeds permitted risk size "
                f"({sizing.position_size}); approval invalidated, create a newly reviewed proposal."
            )
            self._transition(prop, ReviewLifecycleState.INVALIDATED, failure_reason=reason)
            self.save()
            raise OrderValidationError(reason, context={"signal_id": signal_id})

        # 6. Available buying power check
        required_notional = current_price * po.position_size
        if required_notional > available_buying_power:
            reason = (
                f"Insufficient buying power: required={required_notional:.2f}, "
                f"available={available_buying_power:.2f}."
            )
            self._transition(prop, ReviewLifecycleState.FAILED, failure_reason=reason)
            self.save()
            raise PaperTradingError(reason, context={"signal_id": signal_id})

        return prop, sizing.position_size

    def execute_approved(
        self,
        signal_id: str,
        *,
        paper_engine: PaperTradingEngine,
        current_price: float,
        market_data_timestamp: datetime | None = None,
        data_is_fresh: bool = True,
        max_data_age_seconds: float = 300.0,
        atr_value: float | None = None,
        settings: Settings | None = None,
        live_executor: Any | None = None,
        live_confirmation: bool = False,
        risk_engine: RiskManagementEngine | None = None,
        now: datetime | None = None,
    ) -> SignalReviewProposal:
        """Revalidate all safety checks immediately before execution and execute if valid."""
        cfg = settings or get_settings()
        p_rep = paper_engine.portfolio_report()
        portfolio = PortfolioState(
            account_equity=p_rep.total_equity,
            current_drawdown_pct=p_rep.max_drawdown_pct,
            open_notional_value=p_rep.exposure_value,
            open_symbols=[p.symbol for p in p_rep.open_positions],
        )
        prop, _ = self.validate_pre_execution(
            signal_id,
            current_price=current_price,
            market_data_timestamp=market_data_timestamp,
            portfolio=portfolio,
            available_buying_power=p_rep.available_cash,
            data_is_fresh=data_is_fresh,
            max_data_age_seconds=max_data_age_seconds,
            atr_value=atr_value,
            risk_engine=risk_engine,
            already_executed=signal_id in paper_engine._executed_signal_ids,
            now=now,
        )
        po = prop.proposed_order

        # Transition to EXECUTION_REQUESTED
        prop = self._transition(
            prop,
            ReviewLifecycleState.EXECUTION_REQUESTED,
            execution_attempts=prop.execution_attempts + 1,
        )
        self.save()

        # Live boundary check
        if prop.requested_mode == "live":
            if (
                cfg.execution.mode != "live"
                or not cfg.execution.live_trading_enabled
                or not live_confirmation
            ):
                self._transition(
                    prop,
                    ReviewLifecycleState.FAILED,
                    failure_reason=(
                        "Live execution blocked: requires TRADEMIND_EXECUTION__MODE=live, "
                        "TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=true, and separate confirmation."
                    ),
                )
                self.save()
                raise LiveExecutionUnauthorizedError("Live execution not authorized.")
            if live_executor is None:
                self._transition(
                    prop,
                    ReviewLifecycleState.FAILED,
                    failure_reason="No connected live broker adapter configured.",
                )
                self.save()
                raise BrokerAdapterError("No live broker adapter connected.")

        # Execute simulated paper order (using validated po.position_size <= permitted size)
        try:
            from trademind.core.models import OrderRequest, OrderType

            res = paper_engine.submit_order(
                OrderRequest(
                    client_order_id=prop.signal_id,
                    symbol=po.symbol,
                    side=OrderSide.BUY if po.direction == TradeDecision.LONG else OrderSide.SELL,
                    order_type=OrderType.MARKET,
                    quantity=po.position_size,
                    stop_loss=po.stop_loss,
                    take_profit=po.take_profit_1,
                    signal_id=prop.signal_id,
                ),
                reference_price=current_price,
            )
        except PaperTradingError as exc:
            self._transition(prop, ReviewLifecycleState.FAILED, failure_reason=exc.message)
            self.save()
            raise

        updated = self._transition(
            prop,
            ReviewLifecycleState.EXECUTED,
            execution_result=res.model_dump(mode="json"),
        )
        self.save()
        return updated
