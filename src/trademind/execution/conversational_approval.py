"""Conversational handler for Phase 16.1 manual signal review & approval lifecycle."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.exceptions import TradeMindError
from trademind.execution.approval import (
    ApprovalWorkflowStore,
    ReviewLifecycleState,
    SignalReviewProposal,
)
from trademind.execution.proposal_presenter import render_stored_proposal
from trademind.intelligence.skill_router import ConversationalIntent, parse_conversational_intent


class ConversationalApprovalResult(BaseModel):
    """Structured response for manual signal review/approval/rejection/cancellation queries."""

    success: bool
    intent: ConversationalIntent
    message: str
    signal_id: str | None = None
    proposal: SignalReviewProposal | None = None
    proposals: list[SignalReviewProposal] = Field(default_factory=list)
    executed: bool = False
    error: dict[str, Any] | None = None


class ConversationalApprovalHandler:
    """Routes manual approval lifecycle requests without auto-executing or inferring approval."""

    def __init__(self, approvals_path: str | Path = "data/signal_approvals.json") -> None:
        self._store = ApprovalWorkflowStore(approvals_path)

    @property
    def store(self) -> ApprovalWorkflowStore:
        return self._store

    def handle(
        self,
        query: str,
        *,
        expected_params_hash: str | None = None,
        now: datetime | None = None,
    ) -> ConversationalApprovalResult:
        """Handle show-pending, review, approve, reject, cancel, or history requests."""
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        parsed = parse_conversational_intent(query)

        try:
            if parsed.intent == ConversationalIntent.REVIEW_PENDING_SIGNALS:
                pending = self._store.list_pending(now=ref_now)
                return ConversationalApprovalResult(
                    success=True,
                    intent=parsed.intent,
                    message=f"{len(pending)} pending signal proposal(s) awaiting review.",
                    proposals=pending,
                )

            if parsed.intent == ConversationalIntent.REVIEW_SIGNAL:
                sid = parsed.target_signal_id
                prop = self._store.get(sid) if sid else None
                if prop is None:
                    return ConversationalApprovalResult(
                        success=False,
                        intent=parsed.intent,
                        signal_id=sid,
                        message=f"Signal proposal '{sid}' not found.",
                    )
                return ConversationalApprovalResult(
                    success=True,
                    intent=parsed.intent,
                    signal_id=prop.signal_id,
                    proposal=prop,
                    message=render_stored_proposal(prop),
                )

            if parsed.intent == ConversationalIntent.APPROVE_SIGNAL:
                if not parsed.explicit_approval or not parsed.target_signal_id:
                    return ConversationalApprovalResult(
                        success=False,
                        intent=parsed.intent,
                        message="Explicit signal ID required (e.g. 'Approve signal SIG-123').",
                    )
                if parsed.requested_execution_mode == "live":
                    return ConversationalApprovalResult(
                        success=False,
                        intent=parsed.intent,
                        signal_id=parsed.target_signal_id,
                        message=(
                            "Live execution approval is disabled in paper-only safety mode "
                            "(TRADEMIND_EXECUTION__MODE=paper)."
                        ),
                    )
                prop = self._store.approve(
                    parsed.target_signal_id,
                    expected_params_hash=expected_params_hash,
                    mode="paper",
                    now=ref_now,
                )
                return ConversationalApprovalResult(
                    success=True,
                    intent=parsed.intent,
                    signal_id=prop.signal_id,
                    proposal=prop,
                    executed=False,
                    message=(
                        f"Signal {prop.signal_id} approved for {prop.requested_mode} execution "
                        "(not yet executed)."
                    ),
                )

            if parsed.intent == ConversationalIntent.REJECT_SIGNAL:
                if not parsed.target_signal_id:
                    return ConversationalApprovalResult(
                        success=False,
                        intent=parsed.intent,
                        message="Specify signal ID to reject.",
                    )
                prop = self._store.reject(parsed.target_signal_id, now=ref_now)
                return ConversationalApprovalResult(
                    success=True,
                    intent=parsed.intent,
                    signal_id=prop.signal_id,
                    proposal=prop,
                    message=f"Signal {prop.signal_id} marked REJECTED.",
                )

            if parsed.intent == ConversationalIntent.CANCEL_SIGNAL:
                if not parsed.target_signal_id:
                    return ConversationalApprovalResult(
                        success=False,
                        intent=parsed.intent,
                        message="Specify signal ID to cancel.",
                    )
                prop = self._store.cancel(parsed.target_signal_id, now=ref_now)
                return ConversationalApprovalResult(
                    success=True,
                    intent=parsed.intent,
                    signal_id=prop.signal_id,
                    proposal=prop,
                    message=f"Signal {prop.signal_id} marked CANCELLED.",
                )

            if parsed.intent in (
                ConversationalIntent.SHOW_SIGNAL_HISTORY,
                ConversationalIntent.VIEW_APPROVAL_HISTORY,
            ):
                hist = self._store.list_history()
                return ConversationalApprovalResult(
                    success=True,
                    intent=parsed.intent,
                    proposals=hist,
                    message=f"Retrieved {len(hist)} historical signal proposal(s).",
                )

            if parsed.intent == ConversationalIntent.EXPLAIN_TRADE_RISK:
                sid = parsed.target_signal_id
                prop = self._store.get(sid) if sid else None
                if prop is None:
                    return ConversationalApprovalResult(
                        success=False,
                        intent=parsed.intent,
                        signal_id=sid,
                        message=f"Signal proposal '{sid}' not found for risk explanation.",
                    )
                po = prop.proposed_order
                return ConversationalApprovalResult(
                    success=True,
                    intent=parsed.intent,
                    signal_id=prop.signal_id,
                    proposal=prop,
                    message=(
                        f"Risk summary for {prop.signal_id} ({prop.instrument}): "
                        f"entry={po.entry_price}, stop_loss={po.stop_loss}, "
                        f"position_size={po.position_size}, "
                        f"max_estimated_loss=${po.max_estimated_loss:,.2f}, "
                        f"estimated_fees=${prop.estimated_fees:,.2f}, "
                        f"estimated_slippage=${prop.estimated_slippage:,.2f}, "
                        f"R/R={po.risk_reward_ratio}."
                    ),
                )

            if parsed.intent == ConversationalIntent.SHOW_RECENT_APPROVALS:
                approved = [
                    p
                    for p in self._store.list_history()
                    if p.state in (ReviewLifecycleState.APPROVED, ReviewLifecycleState.EXECUTED)
                ]
                return ConversationalApprovalResult(
                    success=True,
                    intent=parsed.intent,
                    proposals=approved,
                    message=f"Retrieved {len(approved)} approved/executed proposal(s).",
                )

            if parsed.intent == ConversationalIntent.SHOW_REJECTED_SIGNALS:
                rejected = [
                    p
                    for p in self._store.list_history()
                    if p.state == ReviewLifecycleState.REJECTED
                ]
                return ConversationalApprovalResult(
                    success=True,
                    intent=parsed.intent,
                    proposals=rejected,
                    message=f"Retrieved {len(rejected)} rejected signal(s).",
                )

            if parsed.intent == ConversationalIntent.SHOW_EXPIRED_PROPOSALS:
                self._store.list_pending(now=ref_now)
                expired = [
                    p for p in self._store.list_history() if p.state == ReviewLifecycleState.EXPIRED
                ]
                return ConversationalApprovalResult(
                    success=True,
                    intent=parsed.intent,
                    proposals=expired,
                    message=f"Retrieved {len(expired)} expired proposal(s).",
                )

            if parsed.intent == ConversationalIntent.SHOW_EXECUTION_HISTORY:
                executed = [
                    p
                    for p in self._store.list_history()
                    if p.state
                    in (
                        ReviewLifecycleState.EXECUTED,
                        ReviewLifecycleState.FAILED,
                        ReviewLifecycleState.EXECUTION_REQUESTED,
                    )
                ]
                return ConversationalApprovalResult(
                    success=True,
                    intent=parsed.intent,
                    proposals=executed,
                    message=f"Retrieved {len(executed)} execution history record(s).",
                )

            return ConversationalApprovalResult(
                success=False,
                intent=parsed.intent,
                message=(
                    "No explicit approval-lifecycle action detected. "
                    "Approval is never inferred from ambiguous text."
                ),
            )
        except TradeMindError as exc:
            return ConversationalApprovalResult(
                success=False,
                intent=parsed.intent,
                signal_id=parsed.target_signal_id,
                message=str(exc),
                error={"type": type(exc).__name__, "message": str(exc), "context": exc.context},
            )
