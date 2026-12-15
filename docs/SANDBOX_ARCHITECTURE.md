# Broker & Exchange Sandbox Architecture

TradeMind AI provides a unified, fail-closed sandbox broker layer (`src/trademind/execution/brokers/`) that connects approved trade proposals to verified testing environments without risking real capital.

---

## 1. Unified Interface (`SandboxBrokerProtocol`)

Defined in `src/trademind/execution/brokers/base.py`:
- Session & Auth: `connect()`, `disconnect()`, `validate_auth()`
- Account & Market: `get_account()`, `get_balance()`, `get_positions()`, `get_market_info(symbol)`
- Orders & Fills: `submit_order(order)`, `get_order_status(order_id, symbol=...)`, `cancel_order(order_id, symbol=...)`, `get_open_orders(symbol=...)`, `get_order_history(symbol=..., limit=...)`, `get_fills(symbol=..., limit=...)`

Unsupported provider operations raise `BrokerUnsupportedOperationError`.

---

## 2. Sandbox Provider Capability Matrix

Managed in `SANDBOX_CAPABILITY_REGISTRY` (`src/trademind/execution/brokers/registry.py`):

| Provider | Markets | Verified Sandbox Endpoint | Supported Order Types | Unsupported / Limitations |
|---|---|---|---|---|
| `alpaca_paper` | `equity` (US stocks & ETFs) | `https://paper-api.alpaca.markets` | `MARKET`, `LIMIT`, `STOP`, `STOP_LIMIT` | No Forex, commodity futures, or cash indices |
| `binance_spot_testnet` | `crypto` (Spot pairs) | `https://testnet.binance.vision` | `MARKET`, `LIMIT`, `STOP_LIMIT` | Spot only (no leveraged shorting, equities, FX, indices, commodities) |
| `ccxt_sandbox` | `crypto` | Exchange-specific `set_sandbox_mode(True)` | `MARKET`, `LIMIT` | Non-crypto markets; requires exchange sandbox verification |
| `forex_cfd_sandbox` | `forex` *(unavailable)* | *(none)* | *(none)* | No official FX/CFD sandbox adapter integrated; use `PaperTradingEngine` |

---

## 3. Configuration & Fail-Closed Safety

Default execution safety remains unchanged in `.env` / `.env.example`:

```env
TRADEMIND_EXECUTION__MODE=paper
TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false
TRADEMIND_EXECUTION__SANDBOX_ENABLED=false
TRADEMIND_EXECUTION__SANDBOX_BROKER=alpaca_paper
TRADEMIND_EXECUTION__SANDBOX_API_KEY=
TRADEMIND_EXECUTION__SANDBOX_API_SECRET=
TRADEMIND_EXECUTION__SANDBOX_BASE_URL=
```

- `AlpacaBrokerAdapter(paper=True)` rejects `https://api.alpaca.markets` and unverified hosts.
- `BinanceSpotTestnetAdapter` rejects `https://api.binance.com` and any host other than `testnet.binance.vision`.
- Adapters default to `read_only=True` and never fall back to production endpoints on sandbox failure.
