# Sandbox Authentication & Account Connectivity

`SandboxConnectivityService` (`src/trademind/execution/brokers/connectivity.py`) verifies read-only authentication, classifies provider health, masks account identifiers, and normalizes sandbox account responses.

---

## 1. Environment Variables

Configure sandbox credentials in `.env` (never commit secrets):

```env
TRADEMIND_EXECUTION__MODE=paper
TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false
TRADEMIND_EXECUTION__SANDBOX_ENABLED=true
TRADEMIND_EXECUTION__SANDBOX_BROKER=alpaca_paper   # or binance_spot_testnet
TRADEMIND_EXECUTION__SANDBOX_API_KEY=<sandbox-key>
TRADEMIND_EXECUTION__SANDBOX_API_SECRET=<sandbox-secret>
TRADEMIND_EXECUTION__SANDBOX_BASE_URL=             # optional override (verified sandbox hosts only)
```

---

## 2. Health States (`SandboxConnectionStatus`)

- `CONNECTED`: Authenticated and retrieved normalized account/balance data.
- `MISSING_CREDENTIALS`: Sandbox API key or secret not configured (`NOT CONFIGURED`).
- `AUTHENTICATION_FAILED`: HTTP 401/403 or invalid API key rejection.
- `RATE_LIMITED`: HTTP 429 rate-limit response.
- `PROVIDER_UNAVAILABLE`: Network outage, timeout, or upstream 5xx error.
- `UNSUPPORTED_SANDBOX`: Provider has no verified sandbox (e.g. `forex_cfd_sandbox`).
- `CONFIGURATION_ERROR`: Live/unverified endpoint URL or invalid provider configuration.

---

## 3. Account Normalization & Security

- `NormalizedSandboxAccount` masks `masked_account_id` (`****5678`) and explicitly records unavailable fields in `unavailable_fields` without inventing values.
- `redact_secrets(...)` scrubs `sandbox_api_key` and `sandbox_api_secret` from status/error messages.
- Production URLs (`https://api.alpaca.markets`, `https://api.binance.com`) are always rejected in sandbox mode.
