# TradeMind AI — Broker & Exchange Sandbox Integration Guide

## 1. Supported Sandbox Adapters
- **Alpaca Paper Trading (`alpaca_paper` / `AlpacaBrokerAdapter`)**: US equities, ETFs, and supported spot crypto (`https://paper-api.alpaca.markets`), `paper=True`, `read_only=True` by default. Supports `connect()`, `validate_auth()`, `get_account()`, `get_balance()`, `get_positions()`, `get_market_info()`, `submit_order()` (`MARKET`, `LIMIT`, `STOP`, `STOP_LIMIT`), `get_order_status()`, `cancel_order()`, `get_open_orders()`, `get_order_history()`, and `get_fills()`.
- **Binance Spot Testnet (`binance_spot_testnet` / `BinanceSpotTestnetAdapter`)**: Spot crypto pairs (`https://testnet.binance.vision`), `read_only=True` by default. Supports `MARKET`, `LIMIT`, `STOP_LIMIT` (spot only; short selling unsupported).
- **CCXT Sandbox (`ccxt_sandbox` / `CCXTBrokerAdapter`)**: Crypto exchanges with verified `set_sandbox_mode(True)`.
- **Forex / CFD (`forex_cfd_sandbox`)**: Currently `sandbox_available=False`; use `PaperTradingEngine`.

See also [SANDBOX_ARCHITECTURE.md](SANDBOX_ARCHITECTURE.md) and [SANDBOX_AUTHENTICATION.md](SANDBOX_AUTHENTICATION.md).

---

## 2. Environment Configuration & Windows PowerShell Setup

Keep live trading disabled in `.env`:

```env
TRADEMIND_EXECUTION__MODE=paper
TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false
TRADEMIND_EXECUTION__SANDBOX_ENABLED=true
TRADEMIND_EXECUTION__SANDBOX_BROKER=alpaca_paper   # or binance_spot_testnet
TRADEMIND_EXECUTION__SANDBOX_API_KEY=<your-sandbox-key>
TRADEMIND_EXECUTION__SANDBOX_API_SECRET=<your-sandbox-secret>
TRADEMIND_EXECUTION__SANDBOX_BASE_URL=
```

Windows PowerShell verification:

```powershell
.\.venv\Scripts\Activate.ps1
.\.venv\Scripts\python.exe -m pytest -q
```

---

## 3. Conversational Sandbox Commands
```powershell
python -m trademind skill --query "Show my connected sandbox account." --state-dir data --offline
python -m trademind skill --query "Review pending signals." --state-dir data --offline
python -m trademind skill --query "Approve signal SIG-123 for sandbox execution." --state-dir data
python -m trademind skill --query "Show the status of my last order." --state-dir data --offline
python -m trademind skill --query "Cancel my pending sandbox order." --state-dir data --offline
```

---

## 4. Order Lifecycle, Risk Controls & Troubleshooting
- **Order Lifecycle (`OrderStatus`)**: `CREATED`, `PENDING`, `SUBMITTED`, `ACCEPTED`, `PARTIALLY_FILLED`, `FILLED`, `CANCEL_REQUESTED`, `CANCELLED`, `REJECTED`, `EXPIRED`, `FAILED`, `UNKNOWN`.
- **Circuit Breaker (`ProviderCircuitBreaker`)**: Trips `OPEN` after repeated provider failures, blocks new orders for that provider without auto-switching, and requires a passing `recover_with_health_check(...)` before reopening.
- **Safety**: `AlpacaBrokerAdapter(paper=True)` and `BinanceSpotTestnetAdapter` reject production endpoints (`api.alpaca.markets`, `api.binance.com`). `SandboxExecutionCoordinator` persists an internal `PENDING` record before calling `submit_order`, verifies final status via `get_order_status`, reconciles fills (`sync_order_status`) and positions (`reconcile_positions`), and never auto-resubmits uncertain `EXECUTION_REQUESTED` records on restart.
- **Troubleshooting & Known Limitations**:
  - `MISSING_CREDENTIALS` / `NOT CONFIGURED`: set `TRADEMIND_EXECUTION__SANDBOX_API_KEY` and `TRADEMIND_EXECUTION__SANDBOX_API_SECRET` in `.env`.
  - Live sandbox API tests are skipped unless `TRADEMIND_RUN_LIVE_TESTS=1` and valid sandbox credentials are configured.
