# Conversational Signal Generation & Explanation

`ConversationalSignalService` (`src/trademind/intelligence/conversational_signals.py`) connects conversational trading requests to `CentralIntelligenceEngine`, `TradeSignalGenerator`, `RiskManagementEngine`, and `SignalTracker` without bypassing strategy thresholds, risk rules, or execution approval.

---

## 1. 13-Step Signal-Generation Workflow

1. Parse request and resolve market/instrument (`parse_conversational_intent`).
2. Retrieve historical OHLCV candles from the configured market-data adapter.
3. Normalize and validate data quality (`MarketDataNormalizer`).
4. Block `BUY`/`SELL` if data is `MISSING`, `INVALID`, or `STALE`.
5. Retrieve optional financial news and economic calendar context.
6. Compute indicators, market structure, and strategy evaluations (`CentralIntelligenceEngine.run`).
7. Aggregate strategy evidence and evaluate risk/position sizing (`TradeSignalGenerator.generate_from_decision`).
8. Determine `BUY` (`LONG`), `SELL` (`SHORT`), or `NO_TRADE`.
9. Validate proposed levels (`_validate_signal_levels`: directional consistency of `entry_price`, `stop_loss`, and `take_profit_1`).
10. Expire stale persisted records (`expires_at <= now`) and deduplicate repeated requests for the same `(symbol, timeframe, direction, timestamp)`.
11. Persist the signal to `signal_tracker.json`.
12. Set `executable_proposal_allowed=False` for `NO_TRADE`.
13. Return `ConversationalSignalResponse` with evidence, estimates disclaimer, and `NoTradeExplanation` when flat.

---

## 2. Confidence & Risk Disclaimers

- **Confidence** (`ConfidenceAssessment`) is a weighted evidence-alignment score in `[0.0, 1.0]`, **not** a calibrated historical win probability.
- **Risk sizing** uses `RiskManagementEngine` (account equity, max risk %, stop distance, exposure limits, and volatility adjustments).
- All entry zones, stop-losses, take-profit targets, position sizes, and max-loss figures are **analytical estimates**, not guaranteed fills or outcomes.

---

## 3. Example Conversational Interactions

- **Signal generation**: `"Generate a signal for BTCUSDT on 1h."` -> returns `BUY`, `SELL`, or `NO_TRADE` with `signal_id`, `strategy_comparisons`, `technical_evidence`, `signal_expiry`, and `invalidation_conditions`.
- **Rejection explanation**: `"Why did you reject the trade?"` -> returns `SignalExplanationResponse(focus="why_rejected")` citing recorded `rejection_reasons` and evaluated strategies.
- **Setup invalidation / max loss / stop methodology**: `"What invalidates this setup?"`, `"What is the maximum estimated loss?"`, `"How was the stop loss calculated?"`.
- **Strategy comparison**: `"Compare the strategies."` -> lists `strategies_evaluated` and selected strategy from persisted tracker state.
