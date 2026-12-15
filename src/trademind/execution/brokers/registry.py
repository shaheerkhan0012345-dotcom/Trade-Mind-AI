"""Phase 17.1 sandbox provider capability registry and safe adapter factory."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from trademind.core.config import ExecutionSettings
from trademind.core.exceptions import BrokerAdapterError
from trademind.core.models import AssetClass, OrderType
from trademind.execution.brokers.alpaca import AlpacaBrokerAdapter
from trademind.execution.brokers.binance_testnet import BinanceSpotTestnetAdapter


class SandboxProviderCapability(BaseModel):
    """Explicit capability declaration for a broker/exchange sandbox provider."""

    provider_name: str
    supported_markets: list[AssetClass] = Field(default_factory=list)
    supported_instruments_note: str
    sandbox_available: bool
    verified_sandbox_endpoints: list[str] = Field(default_factory=list)
    supported_order_types: list[OrderType] = Field(default_factory=list)
    supported_time_in_force: list[str] = Field(default_factory=list)
    min_order_size: float = 0.0
    quantity_precision: float = 0.0
    price_precision: float = 0.0
    supported_account_operations: list[str] = Field(default_factory=list)
    order_status_capabilities: list[str] = Field(default_factory=list)
    unsupported_features: list[str] = Field(default_factory=list)


SANDBOX_CAPABILITY_REGISTRY: dict[str, SandboxProviderCapability] = {
    "alpaca_paper": SandboxProviderCapability(
        provider_name="alpaca_paper",
        supported_markets=[AssetClass.EQUITY, AssetClass.CRYPTO],
        supported_instruments_note=(
            "US equities, equity ETFs (e.g. AAPL, SPY, QQQ), and supported spot crypto pairs."
        ),
        sandbox_available=True,
        verified_sandbox_endpoints=["https://paper-api.alpaca.markets"],
        supported_order_types=[
            OrderType.MARKET,
            OrderType.LIMIT,
            OrderType.STOP,
            OrderType.STOP_LIMIT,
        ],
        supported_time_in_force=["day", "gtc", "ioc", "fok"],
        min_order_size=1.0,
        quantity_precision=1.0,
        price_precision=0.01,
        supported_account_operations=[
            "connect",
            "validate_auth",
            "get_account",
            "get_balance",
            "get_positions",
            "get_market_info",
        ],
        order_status_capabilities=[
            "submit_order",
            "get_order_status",
            "cancel_order",
            "get_open_orders",
            "get_order_history",
        ],
        unsupported_features=[
            "Forex pairs",
            "Commodity futures (GC, CL)",
            "Non-tradable cash indices (SPX, NDX, DJI)",
        ],
    ),
    "binance_spot_testnet": SandboxProviderCapability(
        provider_name="binance_spot_testnet",
        supported_markets=[AssetClass.CRYPTO],
        supported_instruments_note="Binance Spot Testnet crypto pairs (e.g. BTCUSDT, ETHUSDT).",
        sandbox_available=True,
        verified_sandbox_endpoints=["https://testnet.binance.vision"],
        supported_order_types=[OrderType.MARKET, OrderType.LIMIT, OrderType.STOP_LIMIT],
        supported_time_in_force=["GTC", "IOC", "FOK"],
        min_order_size=0.0001,
        quantity_precision=0.0001,
        price_precision=0.01,
        supported_account_operations=[
            "connect",
            "validate_auth",
            "get_account",
            "get_balance",
            "get_market_info",
        ],
        order_status_capabilities=[
            "submit_order",
            "get_order_status",
            "cancel_order",
            "get_open_orders",
            "get_order_history",
            "get_fills",
        ],
        unsupported_features=[
            "Leveraged/margin short selling (spot only)",
            "Equities, Forex, Indices, Commodities",
        ],
    ),
    "ccxt_sandbox": SandboxProviderCapability(
        provider_name="ccxt_sandbox",
        supported_markets=[AssetClass.CRYPTO],
        supported_instruments_note=(
            "CCXT-supported crypto exchanges with verified set_sandbox_mode(True)."
        ),
        sandbox_available=True,
        verified_sandbox_endpoints=["exchange-specific CCXT sandbox URL"],
        supported_order_types=[OrderType.MARKET, OrderType.LIMIT],
        supported_time_in_force=["GTC"],
        min_order_size=0.0001,
        quantity_precision=0.0001,
        price_precision=0.01,
        supported_account_operations=["connect", "get_account", "get_balance", "get_positions"],
        order_status_capabilities=["submit_order", "get_order_status", "cancel_order"],
        unsupported_features=[
            "Non-crypto markets (Forex, Equities, Indices, Commodities)",
            "Exchanges without CCXT sandbox/testnet support",
        ],
    ),
    "forex_cfd_sandbox": SandboxProviderCapability(
        provider_name="forex_cfd_sandbox",
        supported_markets=[AssetClass.FOREX],
        supported_instruments_note="No official Forex/CFD sandbox broker integrated yet.",
        sandbox_available=False,
        verified_sandbox_endpoints=[],
        supported_order_types=[],
        supported_time_in_force=[],
        unsupported_features=[
            "No verified Forex/CFD sandbox broker adapter configured in TradeMind AI; "
            "use paper simulation for Forex/Index/Commodity testing."
        ],
    ),
}


def get_sandbox_capability(provider: str) -> SandboxProviderCapability:
    """Return capability metadata for a sandbox provider or raise BrokerAdapterError."""
    key = provider.strip().lower()
    if key not in SANDBOX_CAPABILITY_REGISTRY:
        raise BrokerAdapterError(
            f"Unknown sandbox provider: {provider!r}.",
            context={"supported": sorted(SANDBOX_CAPABILITY_REGISTRY.keys())},
        )
    return SANDBOX_CAPABILITY_REGISTRY[key]


def list_sandbox_capabilities() -> list[SandboxProviderCapability]:
    """Return all registered sandbox provider capability descriptors."""
    return list(SANDBOX_CAPABILITY_REGISTRY.values())


def build_sandbox_adapter(
    settings: ExecutionSettings,
    *,
    read_only: bool = True,
) -> Any:
    """Build a fail-closed sandbox adapter from ExecutionSettings; never falls back to live."""
    if not settings.sandbox_enabled:
        raise BrokerAdapterError(
            "Sandbox execution is disabled (TRADEMIND_EXECUTION__SANDBOX_ENABLED=false)."
        )
    provider = settings.sandbox_broker.strip().lower()
    cap = get_sandbox_capability(provider)
    if not cap.sandbox_available:
        raise BrokerAdapterError(
            f"Sandbox provider '{provider}' has no verified sandbox environment available."
        )

    api_key = settings.sandbox_api_key.get_secret_value() if settings.sandbox_api_key else ""
    api_secret = (
        settings.sandbox_api_secret.get_secret_value() if settings.sandbox_api_secret else ""
    )
    if not api_key or not api_secret:
        raise BrokerAdapterError(
            f"Missing sandbox credentials for '{provider}' "
            "(TRADEMIND_EXECUTION__SANDBOX_API_KEY / SANDBOX_API_SECRET)."
        )

    if provider == "alpaca_paper":
        return AlpacaBrokerAdapter(
            api_key=api_key,
            api_secret=api_secret,
            paper=True,
            read_only=read_only,
            base_url=settings.sandbox_base_url,
        )
    if provider == "binance_spot_testnet":
        return BinanceSpotTestnetAdapter(
            api_key=api_key,
            api_secret=api_secret,
            base_url=settings.sandbox_base_url or "https://testnet.binance.vision",
            read_only=read_only,
        )
    raise BrokerAdapterError(f"Provider '{provider}' requires an injected CCXT client instance.")
