"""Phase 17.2 unit tests for sandbox authentication, health states, normalization, and redaction."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr
from tests.unit.test_sandbox_architecture_phase17_1 import _MinimalCCXTClient

from trademind.core.config import ExecutionSettings
from trademind.execution.brokers import (
    AlpacaBrokerAdapter,
    BinanceSpotTestnetAdapter,
    CCXTBrokerAdapter,
    SandboxConnectionStatus,
    SandboxConnectivityService,
    mask_account_id,
    redact_secrets,
)


@pytest.mark.unit
def test_missing_credentials_unsupported_and_live_url_rejection() -> None:
    svc = SandboxConnectivityService()

    # Missing credentials -> MISSING_CREDENTIALS
    no_creds = ExecutionSettings(sandbox_enabled=True, sandbox_broker="alpaca_paper")
    rep_missing = svc.check_provider("alpaca_paper", no_creds)
    assert rep_missing.status == SandboxConnectionStatus.MISSING_CREDENTIALS
    assert rep_missing.authenticated is False
    assert "NOT CONFIGURED" in rep_missing.message

    # Unsupported sandbox -> UNSUPPORTED_SANDBOX
    rep_fx = svc.check_provider("forex_cfd_sandbox", no_creds)
    assert rep_fx.status == SandboxConnectionStatus.UNSUPPORTED_SANDBOX

    # Live URL rejected -> CONFIGURATION_ERROR
    live_url_cfg = ExecutionSettings(
        sandbox_enabled=True,
        sandbox_broker="alpaca_paper",
        sandbox_api_key=SecretStr("ak"),
        sandbox_api_secret=SecretStr("as"),
        sandbox_base_url="https://api.alpaca.markets",
    )
    rep_cfg = svc.check_provider("alpaca_paper", live_url_cfg)
    assert rep_cfg.status == SandboxConnectionStatus.CONFIGURATION_ERROR


@pytest.mark.unit
def test_alpaca_and_binance_mocked_normalization_and_health_states() -> None:
    svc = SandboxConnectivityService()
    cfg = ExecutionSettings(
        sandbox_enabled=True,
        sandbox_api_key=SecretStr("SECRET_KEY_VALUE"),
        sandbox_api_secret=SecretStr("SECRET_SEC_VALUE"),
    )

    # 1. Mocked Alpaca paper account normalization
    def alpaca_ok(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v2/account":
            return httpx.Response(
                200,
                json={
                    "id": "acct-987654321",
                    "status": "ACTIVE",
                    "currency": "USD",
                    "cash": "100000.0",
                    "buying_power": "200000.0",
                    "equity": "100000.0",
                    "initial_margin": "0.0",
                },
            )
        if req.url.path in ("/v2/positions", "/v2/orders"):
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    alpaca = AlpacaBrokerAdapter(
        api_key="SECRET_KEY_VALUE",
        api_secret="SECRET_SEC_VALUE",
        paper=True,
        transport=httpx.MockTransport(alpaca_ok),
    )
    rep_a = svc.check_provider("alpaca_paper", cfg, adapter=alpaca)
    assert rep_a.status == SandboxConnectionStatus.CONNECTED
    assert rep_a.authenticated is True
    assert rep_a.account is not None
    assert rep_a.account.masked_account_id == "****4321"
    assert rep_a.account.cash_balance == 100_000.0
    assert rep_a.account.buying_power == 200_000.0
    alpaca.disconnect()

    # 2. Mocked Binance Spot Testnet normalization (unavailable fields explicitly listed)
    def binance_ok(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v3/account":
            return httpx.Response(
                200,
                json={
                    "canTrade": True,
                    "balances": [{"asset": "USDT", "free": "2500.0", "locked": "0.0"}],
                },
            )
        if req.url.path == "/api/v3/openOrders":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    bn = BinanceSpotTestnetAdapter(
        api_key="SECRET_KEY_VALUE",
        api_secret="SECRET_SEC_VALUE",
        transport=httpx.MockTransport(binance_ok),
    )
    rep_b = svc.check_provider("binance_spot_testnet", cfg, adapter=bn)
    assert rep_b.status == SandboxConnectionStatus.CONNECTED
    assert rep_b.account is not None
    assert rep_b.account.cash_balance == 2500.0
    assert "buying_power" in rep_b.account.unavailable_fields
    assert "margin_used" in rep_b.account.unavailable_fields
    bn.disconnect()

    # 3. Mocked CCXT sandbox (gracefully handles BrokerUnsupportedOperationError on open_orders)
    ccxt = CCXTBrokerAdapter(_MinimalCCXTClient(), sandbox=True)
    rep_c = svc.check_provider("ccxt_sandbox", cfg, adapter=ccxt)
    assert rep_c.status == SandboxConnectionStatus.CONNECTED
    assert rep_c.account is not None
    assert "open_orders_count" in rep_c.account.unavailable_fields
    ccxt.disconnect()


@pytest.mark.unit
def test_auth_failure_rate_limit_outage_and_secret_redaction() -> None:
    svc = SandboxConnectivityService()
    cfg = ExecutionSettings(
        sandbox_enabled=True,
        sandbox_api_key=SecretStr("MY_KEY_999"),
        sandbox_api_secret=SecretStr("MY_SECRET_888"),
    )

    # Auth failure (401)
    alpaca_401 = AlpacaBrokerAdapter(
        api_key="MY_KEY_999",
        api_secret="MY_SECRET_888",
        paper=True,
        transport=httpx.MockTransport(lambda req: httpx.Response(401, text="MY_KEY_999 invalid")),
    )
    rep_401 = svc.check_provider("alpaca_paper", cfg, adapter=alpaca_401)
    assert rep_401.status == SandboxConnectionStatus.AUTHENTICATION_FAILED
    assert "MY_KEY_999" not in rep_401.message
    alpaca_401.disconnect()

    # Rate limit (429)
    alpaca_429 = AlpacaBrokerAdapter(
        api_key="MY_KEY_999",
        api_secret="MY_SECRET_888",
        paper=True,
        transport=httpx.MockTransport(lambda req: httpx.Response(429, text="rate limit")),
    )
    assert (
        svc.check_provider("alpaca_paper", cfg, adapter=alpaca_429).status
        == SandboxConnectionStatus.RATE_LIMITED
    )
    alpaca_429.disconnect()

    # Outage (ConnectError)
    def outage(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("MY_SECRET_888 connection failed", request=req)

    bn_down = BinanceSpotTestnetAdapter(
        api_key="MY_KEY_999",
        api_secret="MY_SECRET_888",
        transport=httpx.MockTransport(outage),
    )
    rep_down = svc.check_provider("binance_spot_testnet", cfg, adapter=bn_down)
    assert rep_down.status == SandboxConnectionStatus.PROVIDER_UNAVAILABLE
    assert "MY_SECRET_888" not in rep_down.message
    assert "[REDACTED]" in redact_secrets("key=MY_KEY_999 sec=MY_SECRET_888", cfg)
    assert mask_account_id("12345678") == "****5678"
    bn_down.disconnect()
