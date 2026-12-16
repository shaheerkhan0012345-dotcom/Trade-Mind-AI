# TradeMind AI — Dual-Mode & Combined Trading Analysis Guide

TradeMind AI supports three seamless conversational analysis modes without forcing manual mode selection:

## 1. Automatic Mode Selection
- **Screenshot only** → **Visual Analysis Mode**: Multimodal chart inspection using Layer 1 `knowledge/` and `rules/`.
- **OHLCV CSV or JSON only** → **Quantitative Analysis Mode**: Offline deterministic analysis via `scripts/standalone_analyze.py` (Python stdlib only).
- **Screenshot + OHLCV CSV/JSON** → **Combined Analysis Mode**: Independent visual and quantitative analyses followed by a 9-dimension comparison.

## 2. Mode Rules & Provenance Labels
Always tag reported values with their origin:
- `[visually_estimated]` — read from a chart screenshot (never claim pixel estimates are exact quantitative values; disclose unreadable labels).
- `[quantitatively_calculated]` — computed by `scripts/standalone_analyze.py` or the Python engine.
- `[user_provided]` — symbol, market, timeframe, account equity, or risk percentage supplied by the user.

## 3. Combined Mode Comparison
When both a screenshot and CSV/JSON dataset are provided, verify symbol and timeframe consistency first, then compare independently:
0. Symbol and timeframe match (both must be present, unambiguous, and safely normalized; missing, ambiguous, or mismatched context forces `NO_TRADE` and clears actionable trade levels)
1. Trend direction
2. Market structure
3. Momentum
4. Support and resistance
5. Indicator interpretation
6. Strategy direction
7. Entry areas
8. Stop-loss logic
9. Risk/reward

Never force both methods to agree. If they conflict (e.g., `BUY` vs `SELL` or stale dataset vs newer chart), explain the disagreement and default to `NO_TRADE`.

## 4. Unified 15-Section Trading Report
1. Market and timeframe
2. Analysis mode
3. Data quality
4. Market direction
5. Market structure
6. Indicator analysis
7. Strategy evaluation
8. Entry
9. Stop loss
10. Targets
11. Risk/reward
12. Confidence and uncertainty
13. Reasons supporting the decision
14. Reasons against the decision
15. Final result

## 5. Standalone Execution, Supported Markets & Error Handling
- **No Local Python Install Required**: When uploaded to Claude with Code Execution enabled, Claude runs the bundled `scripts/standalone_analyze.py` (Python stdlib only).
- **Supported Markets**: `crypto`, `forex`, `equity` (`stocks`), `index` (`indices`), `commodity` (`commodities`).
- **Why Live Market Data Is Not Guaranteed**: Claude's isolated code-execution container has no outbound internet access by default. For deterministic quantitative signals without MCP or a local runtime, upload an OHLCV CSV or JSON export.
- **Error Handling**:
  - Unsupported file format, missing OHLCV columns, corrupt/negative candles, or `< 30` bars → explain the exact issue in plain language and return `NO_TRADE` (never fabricate indicators).
  - Missing market metadata (Forex `pip_value_per_lot`, Index/Commodity `contract_multiplier`) → return valid analysis and omit unverified position sizing.
  - Claude environment without code execution → explain that quantitative script execution is unavailable in the current client and offer Visual Analysis on a chart screenshot instead.

