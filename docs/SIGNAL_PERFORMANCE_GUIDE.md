# Signal Performance Tracking Guide

`SignalTracker` (`trademind.execution.tracking.tracker`) records every generated
signal with its unique `signal_id`, strategy, regime, news context, entry/SL/TP,
and expiration.

- **Chronological Evaluation**: `evaluate_candles()` processes only bars strictly after `generated_at`.
- **Conservative Intrabar Tie-Breaker**: If both SL and TP are touched within a single candle, the outcome is marked `AMBIGUOUS_SL_TP` (`realized_r = -1.0`).
- **Unfilled Signals**: Signals that expire before reaching `entry_price` are marked `EXPIRED_UNFILLED` and never counted as executed trades.
- **Category Separation**: `PerformanceAnalyticsEngine` strictly labels forward paper results as `forward_paper_trading` and emits small-sample caveats when `< 30` closed trades exist.
