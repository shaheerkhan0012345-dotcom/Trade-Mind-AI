# TradeMind AI — Broker & Exchange Sandbox Integration Guide (Phase 14.4)

## 1. Supported Sandbox Adapters
- **Alpaca Paper Trading (`AlpacaBrokerAdapter`)**: Equities (`https://paper-api.alpaca.markets`), `paper=True`, `read_only=True` by default. Supports `connect()`, `get_account()`, `get_balance()`, `get_positions()`, `get_market_status()`, `submit_order()` (market, limit, stop, bracket SL/TP), `get_order_status()`, and `cancel_order()`.
- **CCXT Sandbox (`CCXTBrokerAdapter`)**: Crypto spot/perps via `set_sandbox_mode(True)`, `read_only=True` by default.

## 2. Environment Configuration
Keep live trading disabled:
```env
TRADEMIND_EXECUTION__MODE=paper
TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false
TRADEMIND_EXECUTION__SANDBOX_ENABLED=true
TRADEMIND_EXECUTION__SANDBOX_BROKER=alpaca_paper
TRADEMIND_EXECUTION__SANDBOX_API_KEY=<your-paper-key>
TRADEMIND_EXECUTION__SANDBOX_API_SECRET=<your-paper-secret>
```

## 3. Conversational Sandbox Commands
```powershell
python -m trademind skill --query "Show my connected sandbox account." --state-dir data --offline
python -m trademind skill --query "Review pending signals." --state-dir data --offline
python -m trademind skill --query "Approve signal SIG-123 for sandbox execution." --state-dir data
python -m trademind skill --query "Show the status of my last order." --state-dir data --offline
python -m trademind skill --query "Cancel my pending sandbox order." --state-dir data --offline
```

## 4. Safety & Order Verification
- `AlpacaBrokerAdapter` validates endpoints against explicit HTTPS host allowlists (`paper-api.alpaca.markets` for `paper=True`, `api.alpaca.markets` for `paper=False`) and derives `is_sandbox` from the verified endpoint.
- `SandboxExecutionCoordinator` independently validates the broker endpoint, delegates all pre-execution checks (expiry, `order_params_hash`, explicit `market_data_timestamp` freshness, SL/drift, `RiskManagementEngine` permitted size, buying power, duplicate prevention) to `ApprovalWorkflowStore.validate_pre_execution()`, never blindly retries ambiguous timeouts, and verifies actual order status via `get_order_status()` before marking `EXECUTED`.
