# Engineering Fix Report — Phase 11

**Date**: 2026-12-13  
**Repository**: `Trade-Mind-AI`

## 1. Confirmed Issues & Root Causes

1. **Pytest Discovery Failure on `scripts.install_skill`**
   - *Root Cause*: `pyproject.toml` configured `pythonpath = ["src"]`, omitting `"."`. Running `pytest -q` directly (via the `pytest` executable rather than `python -m pytest`) failed with `ModuleNotFoundError: No module named 'scripts'`.
   - *Fix*: Updated `pyproject.toml` to `pythonpath = ["src", "."]`.
2. **Environment Variable Naming Mismatch in `SKILL.md`**
   - *Root Cause*: `SKILL.md` documented `TRADEMIND_EXECUTION_MODE=live` and `TRADEMIND_LIVE_TRADING_ENABLED=true`, whereas `Settings` uses `env_prefix="TRADEMIND_"` and `env_nested_delimiter="__"` (`TRADEMIND_EXECUTION__MODE` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED`).
   - *Fix*: Updated `SKILL.md` to match the actual `pydantic-settings` nested delimiter format and added `test_execution_nested_env_vars_parsing` in `tests/unit/test_config.py`.
3. **Insufficient Live SELL-Order & Short-Selling Risk Validation**
   - *Root Cause*: `AuthorizedLiveExecutor.submit_order` only validated `buying_power` for `OrderSide.BUY`, did not distinguish selling an existing long position from opening a short position, and blocked closing trades at `max_open_positions`.
   - *Fix*: Added `BrokerCapabilities` (`supports_short_selling`, `supports_margin`, `short_margin_requirement`), `LiveExecutionPermissions.allow_short_selling` & `max_position_exposure_usd`, and `_validate_account_and_exposure` in `src/trademind/execution/live/executor.py`, plus `capabilities` on `AlpacaBrokerAdapter` and `CCXTBrokerAdapter`. Uncertain broker submission/status outcomes are logged as `UNCERTAIN`.
4. **Binance Futures Bypassing Shared HTTP Infrastructure**
   - *Root Cause*: `BinanceAdapter.fetch_futures_metrics` called `self._futures_client.get(...)` directly, bypassing `BaseMarketDataAdapter._request_json` (no retries, backoff, throttling, or rate-limit tracking).
   - *Fix*: Added optional `client: httpx.Client | None = None` to `BaseMarketDataAdapter._request_json` and routed `/fapi/v1/openInterest` and `/fapi/v1/fundingRate` through it with strict payload validation.

## 2. Files Changed

- `pyproject.toml`
- `SKILL.md`
- `src/trademind/intelligence/market_data/base.py`
- `src/trademind/intelligence/market_data/binance.py`
- `src/trademind/execution/live/executor.py`
- `src/trademind/execution/live/__init__.py`
- `src/trademind/execution/brokers/alpaca.py`
- `src/trademind/execution/brokers/ccxt_adapter.py`
- `tests/unit/test_config.py`
- `tests/unit/test_live_sell_and_binance_futures.py`
- `CHANGELOG.md`, `docs/ENGINEERING_FIX_REPORT.md`, `docs/VERIFICATION_MATRIX.md`, `docs/SECURITY_REVIEW.md`

## 3. Remaining Risks

- All external API and broker adapters remain **mock-tested only**; live sandbox/testnet connectivity has not been executed due to lack of live credentials.
- `src/trademind/mcp/server.py` (`FastMCP`) requires installing the optional `.[mcp]` extra.
