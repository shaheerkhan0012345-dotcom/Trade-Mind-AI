"""Layer 3: Standardized Broker and Exchange Adapters."""

from trademind.execution.brokers.alpaca import AlpacaBrokerAdapter
from trademind.execution.brokers.base import (
    BrokerUnsupportedOperationError,
    SandboxBrokerProtocol,
)
from trademind.execution.brokers.binance_testnet import BinanceSpotTestnetAdapter
from trademind.execution.brokers.ccxt_adapter import CCXTBrokerAdapter, CCXTClientLike
from trademind.execution.brokers.connectivity import (
    NormalizedSandboxAccount,
    SandboxConnectionStatus,
    SandboxConnectivityService,
    SandboxHealthReport,
    mask_account_id,
    normalize_sandbox_account,
    redact_secrets,
)
from trademind.execution.brokers.registry import (
    SANDBOX_CAPABILITY_REGISTRY,
    SandboxProviderCapability,
    build_sandbox_adapter,
    get_sandbox_capability,
    list_sandbox_capabilities,
)

__all__ = [
    "SANDBOX_CAPABILITY_REGISTRY",
    "AlpacaBrokerAdapter",
    "BinanceSpotTestnetAdapter",
    "BrokerUnsupportedOperationError",
    "CCXTBrokerAdapter",
    "CCXTClientLike",
    "NormalizedSandboxAccount",
    "SandboxBrokerProtocol",
    "SandboxConnectionStatus",
    "SandboxConnectivityService",
    "SandboxHealthReport",
    "SandboxProviderCapability",
    "build_sandbox_adapter",
    "get_sandbox_capability",
    "list_sandbox_capabilities",
    "mask_account_id",
    "normalize_sandbox_account",
    "redact_secrets",
]
