"""Phase 17.2 sandbox authentication, health checks, and account normalization."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.config import ExecutionSettings
from trademind.core.exceptions import BrokerAdapterError
from trademind.core.logging import get_logger
from trademind.execution.brokers.alpaca import AlpacaBrokerAdapter, validate_alpaca_endpoint
from trademind.execution.brokers.base import BrokerUnsupportedOperationError
from trademind.execution.brokers.binance_testnet import (
    BinanceSpotTestnetAdapter,
    validate_binance_testnet_endpoint,
)
from trademind.execution.brokers.registry import get_sandbox_capability

logger = get_logger("trademind.execution.brokers.connectivity")


class SandboxConnectionStatus(StrEnum):
    CONNECTED = "CONNECTED"
    AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED"
    MISSING_CREDENTIALS = "MISSING_CREDENTIALS"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    RATE_LIMITED = "RATE_LIMITED"
    UNSUPPORTED_SANDBOX = "UNSUPPORTED_SANDBOX"
    CONFIGURATION_ERROR = "CONFIGURATION_ERROR"


class NormalizedSandboxAccount(BaseModel):
    """Unified sandbox account snapshot; unavailable fields remain None."""

    provider: str
    masked_account_id: str | None = None
    currency: str | None = None
    cash_balance: float | None = None
    available_balance: float | None = None
    buying_power: float | None = None
    equity: float | None = None
    margin_used: float | None = None
    open_positions_count: int | None = None
    open_orders_count: int | None = None
    environment: str = "sandbox"
    unavailable_fields: list[str] = Field(default_factory=list)


class SandboxHealthReport(BaseModel):
    """Connection and authentication health check result for a sandbox provider."""

    provider: str
    status: SandboxConnectionStatus
    endpoint: str | None = None
    authenticated: bool = False
    latency_ms: float | None = None
    account: NormalizedSandboxAccount | None = None
    message: str
    checked_at: datetime = Field(default_factory=lambda: datetime.now(tz=UTC))


def mask_account_id(raw_id: str | None) -> str | None:
    """Mask account identifiers so full IDs are never printed or logged."""
    if not raw_id:
        return None
    cleaned = str(raw_id).strip()
    if not cleaned:
        return None
    if len(cleaned) <= 4:
        return "****"
    return f"****{cleaned[-4:]}"


def redact_secrets(text: str, settings: ExecutionSettings) -> str:
    """Remove any configured sandbox/broker secrets from error or status strings."""
    out = text
    for sec in (
        settings.sandbox_api_key,
        settings.sandbox_api_secret,
        settings.broker_api_key,
        settings.broker_api_secret,
    ):
        if sec is not None:
            val = sec.get_secret_value()
            if val:
                out = out.replace(val, "[REDACTED]")
    return out


def _classify_adapter_error(msg: str) -> SandboxConnectionStatus:
    low = msg.lower()
    if any(
        code in low
        for code in ("401", "403", "unauthorized", "forbidden", "invalid api-key", "-2015", "-2014")
    ):
        return SandboxConnectionStatus.AUTHENTICATION_FAILED
    if any(code in low for code in ("429", "rate limit", "too many requests")):
        return SandboxConnectionStatus.RATE_LIMITED
    if any(w in low for w in ("rejected", "invalid or insecure", "unrecognized")):
        return SandboxConnectionStatus.CONFIGURATION_ERROR
    return SandboxConnectionStatus.PROVIDER_UNAVAILABLE


def normalize_sandbox_account(
    provider: str,
    *,
    raw_account: dict[str, Any],
    raw_balance: dict[str, float],
    positions_count: int | None,
    orders_count: int | None,
) -> NormalizedSandboxAccount:
    """Normalize provider account & balance responses without fabricating missing fields."""
    unavailable: list[str] = []
    prov = provider.strip().lower()

    acct_id = mask_account_id(
        str(
            raw_account.get("account_id")
            or raw_account.get("id")
            or raw_account.get("account_number")
            or ""
        )
        or None
    )
    if acct_id is None:
        unavailable.append("masked_account_id")

    currency = raw_account.get("currency")
    cash: float | None = None
    avail: float | None = None
    bp: float | None = None
    equity: float | None = None
    margin_used: float | None = None

    if prov == "alpaca_paper":
        cash = (
            float(raw_account["cash"])
            if raw_account.get("cash") is not None
            else raw_balance.get("cash")
        )
        bp = (
            float(raw_account["buying_power"])
            if raw_account.get("buying_power") is not None
            else raw_balance.get("buying_power")
        )
        avail = bp if bp is not None else cash
        equity = (
            float(raw_account["equity"])
            if raw_account.get("equity") is not None
            else raw_balance.get("equity")
        )
        if raw_account.get("initial_margin") is not None:
            margin_used = float(raw_account["initial_margin"])
        else:
            unavailable.append("margin_used")
    elif prov == "binance_spot_testnet":
        currency = currency or ("USDT" if "USDT" in raw_balance else None)
        if currency and currency in raw_balance:
            cash = float(raw_balance[currency])
            avail = float(raw_balance[currency])
        unavailable.extend(["buying_power", "equity", "margin_used"])
    else:
        currency = currency or (next(iter(raw_balance.keys()), None) if raw_balance else None)
        if currency and currency in raw_balance:
            cash = float(raw_balance[currency])
            avail = float(raw_balance[currency])
        unavailable.extend(["buying_power", "equity", "margin_used"])

    if positions_count is None:
        unavailable.append("open_positions_count")
    if orders_count is None:
        unavailable.append("open_orders_count")

    return NormalizedSandboxAccount(
        provider=prov,
        masked_account_id=acct_id,
        currency=str(currency) if currency else None,
        cash_balance=cash,
        available_balance=avail,
        buying_power=bp,
        equity=equity,
        margin_used=margin_used,
        open_positions_count=positions_count,
        open_orders_count=orders_count,
        environment="sandbox",
        unavailable_fields=list(dict.fromkeys(unavailable)),
    )


class SandboxConnectivityService:
    """Performs read-only sandbox authentication checks and account normalization."""

    def check_provider(
        self,
        provider: str,
        settings: ExecutionSettings,
        *,
        adapter: Any | None = None,
    ) -> SandboxHealthReport:
        """Check sandbox connectivity and auth without exposing secrets or live fallback."""
        prov = provider.strip().lower()
        checked_at = datetime.now(tz=UTC)
        try:
            cap = get_sandbox_capability(prov)
        except BrokerAdapterError as exc:
            return SandboxHealthReport(
                provider=prov,
                status=SandboxConnectionStatus.CONFIGURATION_ERROR,
                message=redact_secrets(str(exc), settings),
                checked_at=checked_at,
            )

        if not cap.sandbox_available:
            return SandboxHealthReport(
                provider=prov,
                status=SandboxConnectionStatus.UNSUPPORTED_SANDBOX,
                message=f"Provider '{prov}' has no verified sandbox environment.",
                checked_at=checked_at,
            )

        owns_adapter = adapter is None
        endpoint = cap.verified_sandbox_endpoints[0] if cap.verified_sandbox_endpoints else None

        if owns_adapter:
            api_key = (
                settings.sandbox_api_key.get_secret_value() if settings.sandbox_api_key else ""
            )
            api_secret = (
                settings.sandbox_api_secret.get_secret_value()
                if settings.sandbox_api_secret
                else ""
            )
            if not api_key or not api_secret:
                return SandboxHealthReport(
                    provider=prov,
                    status=SandboxConnectionStatus.MISSING_CREDENTIALS,
                    endpoint=endpoint,
                    message=f"NOT CONFIGURED: missing sandbox credentials for '{prov}'.",
                    checked_at=checked_at,
                )
            try:
                if prov == "alpaca_paper":
                    target_url = settings.sandbox_base_url or "https://paper-api.alpaca.markets"
                    endpoint, _ = validate_alpaca_endpoint(target_url, paper=True)
                    adapter = AlpacaBrokerAdapter(
                        api_key=api_key,
                        api_secret=api_secret,
                        paper=True,
                        read_only=True,
                        base_url=endpoint,
                    )
                elif prov == "binance_spot_testnet":
                    target_url = settings.sandbox_base_url or "https://testnet.binance.vision"
                    endpoint = validate_binance_testnet_endpoint(target_url)
                    adapter = BinanceSpotTestnetAdapter(
                        api_key=api_key,
                        api_secret=api_secret,
                        base_url=endpoint,
                        read_only=True,
                    )
                else:
                    return SandboxHealthReport(
                        provider=prov,
                        status=SandboxConnectionStatus.CONFIGURATION_ERROR,
                        message=f"Provider '{prov}' requires an injected CCXT client.",
                        checked_at=checked_at,
                    )
            except BrokerAdapterError as exc:
                return SandboxHealthReport(
                    provider=prov,
                    status=SandboxConnectionStatus.CONFIGURATION_ERROR,
                    endpoint=endpoint,
                    message=redact_secrets(str(exc), settings),
                    checked_at=checked_at,
                )

        assert adapter is not None
        t0 = time.monotonic()
        try:
            raw_acct = adapter.get_account()
            raw_bal = adapter.get_balance()
            pos_count: int | None = None
            ord_count: int | None = None
            try:
                pos_count = len(adapter.get_positions())
            except BrokerUnsupportedOperationError:
                pos_count = None
            try:
                ord_count = len(adapter.get_open_orders())
            except BrokerUnsupportedOperationError:
                ord_count = None

            norm_acct = normalize_sandbox_account(
                prov,
                raw_account=raw_acct,
                raw_balance=raw_bal,
                positions_count=pos_count,
                orders_count=ord_count,
            )
            latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
            logger.info("Sandbox provider %s connected (latency=%.2fms).", prov, latency_ms)
            return SandboxHealthReport(
                provider=prov,
                status=SandboxConnectionStatus.CONNECTED,
                endpoint=getattr(adapter, "base_url", endpoint),
                authenticated=True,
                latency_ms=latency_ms,
                account=norm_acct,
                message=f"Connected and authenticated to {prov} sandbox.",
                checked_at=checked_at,
            )
        except Exception as exc:
            safe_msg = redact_secrets(str(exc), settings)
            status = _classify_adapter_error(safe_msg)
            logger.warning("Sandbox check failed for %s (%s): %s", prov, status.value, safe_msg)
            return SandboxHealthReport(
                provider=prov,
                status=status,
                endpoint=getattr(adapter, "base_url", endpoint),
                authenticated=False,
                message=safe_msg,
                checked_at=checked_at,
            )
        finally:
            if owns_adapter and hasattr(adapter, "disconnect"):
                adapter.disconnect()
