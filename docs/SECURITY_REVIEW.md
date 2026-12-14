# Security Review — TradeMind AI

## 1. Execution Safeguards
- **Safe Defaults**: `ExecutionSettings.mode == "paper"` and `live_trading_enabled == False`. Setting `mode="live"` without `live_trading_enabled=True` raises `ConfigurationError`.
- **Multi-Gate Live Authorization**: `AuthorizedLiveExecutor` requires `mode="live"`, `live_trading_enabled=True`, `explicit_user_authorization=True`, `allow_live_orders=True`, explicit `stop_loss`, and user order confirmation.
- **SELL / Short-Selling Controls**: Distinguishes closing/reducing an existing long position from opening a short position. Short selling is blocked unless both `BrokerCapabilities.supports_short_selling` and `LiveExecutionPermissions.allow_short_selling` are `True` and margin/equity requirements are satisfied. These generic pre-trade checks are conservative guardrails and do **not** replace broker-specific Reg-T, exchange maintenance margin, or short-borrow availability rules.
- **Kill Switch & Idempotency**: `activate_kill_switch()` immediately blocks all subsequent live orders; `client_order_id` deduplication prevents duplicate order submissions; uncertain broker responses are logged as `UNCERTAIN`.

## 2. Credential Handling
- All API keys and broker secrets use `pydantic.SecretStr`.
- `SecretRedactionFilter` masks collected secrets (`***REDACTED***`) in log output.
- `.gitignore` excludes `.env` and `.env.*` (only `.env.example` is tracked).
- Read-only Layer 2 research keys are isolated from Layer 3 live execution keys.

## 3. Untrusted External Data
- `NewsProcessor.process` runs `sanitize_untrusted_text` to strip HTML tags and control characters and neutralize common prompt-injection phrases (`ignore previous instructions`, `<system>`, `system:`).

## 4. Remaining Security Limitations
- No live broker sandbox/testnet penetration testing has been performed yet.
- `CCXTBrokerAdapter` and `AlpacaBrokerAdapter` rely on caller-supplied credentials; users must still configure read-only vs. trade-only IP-restricted keys at the exchange/broker.

- **Phase 14.6 Execution-Safety Hardening**: `validate_alpaca_endpoint()` enforces strict HTTPS host allowlists (`paper-api.alpaca.markets` for sandbox) and fail-closed `is_sandbox` derivation; `ApprovalWorkflowStore.validate_pre_execution()` unifies paper & sandbox validation with fail-closed `market_data_timestamp` freshness and strict `proposed_size <= permitted_size` enforcement (invalidating oversized approvals without silent mutation).
