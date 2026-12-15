"""Phase 17.5 multi-provider circuit breaker, exposure reporting, and audit models."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.exceptions import BrokerAdapterError
from trademind.core.models import OrderResult, Position


class CircuitBreakerState(StrEnum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class ProviderCircuitStatus(BaseModel):
    provider: str
    state: CircuitBreakerState = CircuitBreakerState.CLOSED
    consecutive_failures: int = 0
    last_failure_reason: str | None = None
    opened_at: datetime | None = None
    last_health_check_at: datetime | None = None


class ProviderCircuitBreaker:
    """Per-provider circuit breaker preventing repeated failing order submissions."""

    def __init__(self, *, failure_threshold: int = 3) -> None:
        self._threshold = max(1, int(failure_threshold))
        self._states: dict[str, ProviderCircuitStatus] = {}

    def get_status(self, provider: str) -> ProviderCircuitStatus:
        key = provider.strip().lower()
        if key not in self._states:
            self._states[key] = ProviderCircuitStatus(provider=key)
        return self._states[key]

    def ensure_closed(self, provider: str) -> None:
        st = self.get_status(provider)
        if st.state == CircuitBreakerState.OPEN:
            raise BrokerAdapterError(
                f"Circuit breaker OPEN for provider '{st.provider}': "
                f"{st.last_failure_reason or 'repeated failures'}; "
                "successful health check required before reopening.",
                context={"provider": st.provider, "failures": st.consecutive_failures},
            )

    def record_success(
        self, provider: str, *, now: datetime | None = None
    ) -> ProviderCircuitStatus:
        ref = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        key = provider.strip().lower()
        st = ProviderCircuitStatus(
            provider=key,
            state=CircuitBreakerState.CLOSED,
            consecutive_failures=0,
            last_health_check_at=ref,
        )
        self._states[key] = st
        return st

    def record_failure(
        self, provider: str, reason: str, *, now: datetime | None = None
    ) -> ProviderCircuitStatus:
        ref = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        cur = self.get_status(provider)
        failures = cur.consecutive_failures + 1
        new_state = (
            CircuitBreakerState.OPEN if failures >= self._threshold else CircuitBreakerState.CLOSED
        )
        updated = cur.model_copy(
            update={
                "state": new_state,
                "consecutive_failures": failures,
                "last_failure_reason": reason,
                "opened_at": ref if new_state == CircuitBreakerState.OPEN else cur.opened_at,
            }
        )
        self._states[cur.provider] = updated
        return updated

    def recover_with_health_check(
        self, provider: str, broker: Any, *, now: datetime | None = None
    ) -> ProviderCircuitStatus:
        """Require a genuine successful health check before reopening an OPEN circuit."""
        ref = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        healthy = False
        try:
            if hasattr(broker, "validate_auth"):
                healthy = bool(broker.validate_auth())
            elif hasattr(broker, "connect"):
                acct = broker.connect()
                healthy = bool(acct)
        except Exception as exc:
            return self.record_failure(provider, str(exc), now=ref)

        if healthy:
            return self.record_success(provider, now=ref)
        return self.record_failure(provider, "Health check returned unhealthy.", now=ref)


class PortfolioExposureReport(BaseModel):
    """Normalized multi-dimensional portfolio exposure breakdown."""

    calculated_at: datetime
    account_equity: float
    total_exposure_value: float = 0.0
    total_exposure_pct: float = 0.0
    pending_orders_exposure: float = 0.0
    by_instrument: dict[str, float] = Field(default_factory=dict)
    by_market: dict[str, float] = Field(default_factory=dict)
    by_provider: dict[str, float] = Field(default_factory=dict)
    by_asset_class: dict[str, float] = Field(default_factory=dict)
    by_direction: dict[str, float] = Field(default_factory=dict)
    incomplete_calculations: list[str] = Field(default_factory=list)


def compute_portfolio_exposure(
    *,
    account_equity: float,
    provider: str,
    positions: list[Position],
    open_orders: list[OrderResult] | None = None,
    open_orders_unavailable_reason: str | None = None,
    asset_class_by_symbol: dict[str, str] | None = None,
    now: datetime | None = None,
) -> PortfolioExposureReport:
    """Compute normalized exposure across instruments, markets, providers, and directions."""
    ref = now.astimezone(UTC) if now else datetime.now(tz=UTC)
    by_inst: dict[str, float] = {}
    by_mkt: dict[str, float] = {}
    by_prov: dict[str, float] = {}
    by_ac: dict[str, float] = {}
    by_dir: dict[str, float] = {}
    incomplete: list[str] = []

    if open_orders_unavailable_reason:
        incomplete.append(open_orders_unavailable_reason)

    ac_map = asset_class_by_symbol or {}
    total = 0.0
    for pos in positions:
        px = pos.current_price if pos.current_price is not None else pos.entry_price
        if px <= 0:
            incomplete.append(f"Position {pos.symbol} missing reliable price.")
            continue
        val = abs(px * pos.quantity)
        total += val
        by_inst[pos.symbol] = round(by_inst.get(pos.symbol, 0.0) + val, 2)
        ac_key = ac_map.get(pos.symbol, "unknown")
        by_mkt[ac_key] = round(by_mkt.get(ac_key, 0.0) + val, 2)
        by_ac[ac_key] = round(by_ac.get(ac_key, 0.0) + val, 2)
        by_prov[provider] = round(by_prov.get(provider, 0.0) + val, 2)
        dir_key = pos.side.value
        by_dir[dir_key] = round(by_dir.get(dir_key, 0.0) + val, 2)

    pending_exp = 0.0
    if open_orders:
        for ord_item in open_orders:
            rem = max(0.0, ord_item.filled_quantity)
            if ord_item.average_fill_price and rem > 0:
                pending_exp += rem * ord_item.average_fill_price

    total_pct = round((total / account_equity) * 100.0, 2) if account_equity > 0 else 0.0
    return PortfolioExposureReport(
        calculated_at=ref,
        account_equity=account_equity,
        total_exposure_value=round(total, 2),
        total_exposure_pct=total_pct,
        pending_orders_exposure=round(pending_exp, 2),
        by_instrument=by_inst,
        by_market=by_mkt,
        by_provider=by_prov,
        by_asset_class=by_ac,
        by_direction=by_dir,
        incomplete_calculations=incomplete,
    )


class SandboxExecutionAuditEntry(BaseModel):
    """Structured Phase 17.5 execution audit record (secrets never included)."""

    timestamp: datetime
    signal_id: str
    proposal_id: str
    proposal_version: int
    approval_id: str | None = None
    execution_id: str
    provider: str
    account_environment: str
    risk_validation_result: str
    order_request_summary: dict[str, Any] = Field(default_factory=dict)
    provider_response_summary: dict[str, Any] = Field(default_factory=dict)
    final_order_status: str
