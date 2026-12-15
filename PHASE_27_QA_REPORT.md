# TradeMind AI — Phase 27 & Final QA Report

**Scope**: Complete regression, standalone quantitative, dual-mode, multi-market, packaging, compatibility, and security QA across TradeMind AI.

---

## 1. Tests Executed & Summary Counts
- **Full pytest Suite** (247 collected):
  - **Passed**: 245
  - **Failed**: 0
  - **Skipped**: 2
    1. tests/integration/test_live_providers.py::test_live_providers_smoke (TRADEMIND_RUN_LIVE_TESTS=1 not set)
    2. tests/integration/test_phase17_6_sandbox_e2e.py::test_live_sandbox_connectivity_if_configured (TRADEMIND_RUN_LIVE_TESTS=1 with sandbox credentials not set)
- **Static & Security Checks**:
  - ruff format --check src tests scripts: exited 0 (197 files already formatted)
  - ruff check .: exited 0 (All checks passed!)
  - mypy src: exited 0 (Success: no issues found in 114 source files)
  - scripts/secret_scan.py --root . --zip dist/trademind-ai-skill.zip & 0.1.0.zip: exited 0 (0 findings)
  - scripts/install_skill.py --validate-zip dist/trademind-ai-skill.zip: OK (0 errors)

## 2. Coverage by QA Area
1. CSV & JSON inputs, strict validation, and stdlib-only isolated python -I execution.
2. Screenshot instructions preserved in SKILL.md.
3. Combined analysis (BUY+BUY, SELL+SELL, BUY+SELL -> cleared NO_TRADE + quantitative_audit, missing/invalid/insufficient visual evidence, NO_TRADE from either side).
4. All 5 market categories (crypto, forex, equity, index, commodity) with valid, missing, zero/negative, fractional-step, tick-value, and multi-currency metadata.
5. Mathematical & risk calculations (SMA, EMA, RSI neutral=50.0, ATR, MACD, ADX, Bollinger Bands, 1.5*ATR SL, R:R >= 1.5, theoretical vs broker quantity).
6. Incomplete candle handling (is_closed=False, --exclude-unverified-latest, --confirm-latest-closed).
7. Packaging hygiene: excludes .env*, .venv, __pycache__, .pyc, .db, .log, and src/.

## 3. Verification Boundaries
- **Verified Locally**: All 245 passing tests, python -I ZIP extraction run, MCP runtime tests, and mock-provider/sandbox tests.
- **Verified in Claude**: UNTESTED (manual upload and container execution checklist in CLAUDE_INSTALLATION_TEST_CHECKLIST.md).
- **Requires External Runtime**: Live market data, live news/calendar, persistent data/ paper trading, and broker sandbox execution.
