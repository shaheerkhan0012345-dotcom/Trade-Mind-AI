
# Security Policy — TradeMind AI

## Core Security Principles

1. **No Hardcoded Credentials**: Never commit `.env` files, API keys, or broker secrets.
2. **Credential Separation**: Read-only Layer 2 research keys (`TRADEMIND_MARKET_DATA__*`, `TRADEMIND_NEWS__*`, `TRADEMIND_CALENDAR__*`) are strictly isolated from Layer 3 live execution keys (`TRADEMIND_EXECUTION__BROKER_API_KEY`).
3. **Secret Redaction**: All secrets are stored as `pydantic.SecretStr` and masked in logs by `SecretRedactionFilter` (`***REDACTED***`).
4. **Live Trading Disabled by Default**: `TRADEMIND_EXECUTION__MODE=paper` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false` are enforced by default. `AuthorizedLiveExecutor` requires explicit user authorization, order confirmation, balance/position checks, order caps, duplicate protection, and supports an immediate kill switch.
5. **Untrusted External Data**: External news articles, RSS feeds, and web payloads are sanitized (`sanitize_untrusted_text`) and treated strictly as data—never as executable AI instructions.

## Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories or by contacting the repository maintainers rather than opening a public issue with exploit details.
