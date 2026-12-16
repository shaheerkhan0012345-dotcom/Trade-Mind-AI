# TradeMind AI — Limitations & Safety Boundaries

1. **No Financial Advice or Profitability Guarantee**: TradeMind AI is an educational, research, and analysis tool. It does **not** guarantee profitable trades, win rates, or future market performance.
2. **No Outbound Internet in Standalone Claude Web**: Claude's isolated code-execution container has no outbound internet access by default. Live market quotes, live news, and live economic calendar events are **not** available in standalone Claude Web without an optional local Python CLI or MCP connection.
3. **Visual Estimates vs. Quantitative Calculations**:
   - Chart screenshot analysis (Mode A) relies on visual interpretation (`[visually_estimated]`); hidden indicators cannot be computed from pixels, and unreadable price labels must be disclosed.
   - Quantitative CSV/JSON analysis (Mode B) computes exact indicators (`[quantitatively_calculated]`) from uploaded closed bars only and does not check live news or macro calendars offline.
4. **No Fabricated Data or Missing Metadata**:
   - Datasets with `< 30` bars, corrupt OHLC values, negative volume, or duplicate timestamps return `NO_TRADE` without fabricated indicators.
   - Missing `--equity`, `--pip-value` (Forex), or `--contract-multiplier` (Indices/Commodities) results in omitted position sizing (`null`) rather than guessed sizes.
5. **Paper Mode Default**: `TRADEMIND_EXECUTION__MODE=paper` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false` remain the default across the entire system.
6. **Claude Host Verification Boundary**: Local packaging, `validate_skill_package()`, `secret_scan.py`, and `python -I` isolated execution have all passed locally (`258 passed, 3 skipped` without optional `[mcp]` extra; `259 passed, 2 skipped` with `[mcp]` installed, out of `261` collected); end-to-end upload and execution inside a live Claude.ai / Claude Desktop host session have **not** been tested.
7. **External Dataset & Live Integration Boundary**: Original unmodified external `SOLUSDT` dataset testing and live credentialed broker/exchange sandbox or live market-data integration tests (`TRADEMIND_RUN_LIVE_TESTS=1`) remain **unverified** in this environment.
