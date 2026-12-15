# TradeMind AI — Historical Backtesting & Strategy Research Guide (Phase 19)

## 1. Safety & Governance Boundaries

- **Paper-Only Default**: `TRADEMIND_EXECUTION__MODE=paper` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false` are preserved across all backtesting and research workflows.
- **No Real Orders**: Historical backtesting (`HistoricalBacktestRunner`) and research optimization (`StrategyResearchEngine`, `UnifiedResearchWorkflow`) never submit exchange or broker orders.
- **No Automatic Strategy Promotion**: Optimized parameters and qualified research reports are persisted separately under `data/research/` and never overwrite active production strategy configurations. Promotion requires an explicit, auditable `UnifiedResearchStore.record_promotion(...)` call with `approved_by` and `rationale`.

---

## 2. Dataset Requirements (`HistoricalDataEngine`)

- Supported inputs: local `.csv` / `.json` files (`load_from_file`) or `MarketDataAdapter.fetch_ohlcv` (`fetch_from_adapter`).
- Validation rules:
  - Timestamps converted to UTC and sorted chronologically.
  - Duplicate timestamps deduplicated; invalid OHLCV rows (`<= 0`, `high < low`, non-finite) rejected.
  - Incomplete/future bars filtered using `as_of`.
  - Missing candle gaps detected against `TIMEFRAME_DURATIONS`, respecting `MARKET_PROFILES.has_weekend_closure`.
- Market rules (`MARKET_PROFILES`):
  - `crypto`: 24/7 continuous, all timeframes (`1m`–`1w`), reliable exchange volume.
  - `forex`: `1h`, `4h`, `1d`, `1w`; weekend gaps expected; tick volume unreliable by default.
  - `equity`: `1h`, `4h`, `1d`, `1w`; exchange sessions; verify corporate-action adjustments externally.
  - `commodity`: `1d`, `1w`; spot vs futures contract multipliers must be set via `InstrumentConstraints`.
  - `index`: `1h`, `4h`, `1d`, `1w`; flagged `directly_tradable=False` (cash index series are non-tradable reference data).

---

## 3. Backtesting & Execution Simulation (`HistoricalBacktestRunner`)

- **Causal Execution**: Strategies evaluate strictly on `bars[:i+1]`. Orders emitted at bar `i` close are queued and filled on bar `i+1`+ (`MARKET` at next bar open; `LIMIT`, `STOP`, `STOP_LIMIT` via `try_fill_entry_on_bar`).
- **Simple `BacktestEngine` Quickstart**:
  ```python
  from trademind.execution.backtest import BacktestConfig, BacktestEngine

  engine = BacktestEngine(BacktestConfig(initial_capital=100_000.0, fee_bps_per_side=5.0))
  # Strategy receives only bars[:i+1]; fills occur at bars[i+1].open
  ```
- **12 Core `PerformanceMetrics` Fields**: `win_rate`, `profit_factor`, `expectancy`, `net_profit`, `gross_profit`, `gross_loss`, `max_drawdown_pct`, `sharpe_ratio`, `sortino_ratio`, `average_r_multiple`, `recovery_factor`, `trade_frequency_per_100_bars`.
- **Conservative Intrabar Ordering**: When both `stop_loss` and `take_profit` are touched on the same candle, `stop_loss_ambiguous_bar` is always executed first and counted in `ambiguous_bars_count`.
- **Gap-Through-Stop**: When a bar opens beyond `stop_loss`, exit executes at `bar.open` (`gap_stop_loss`).
- **Fees, Slippage & Financing**:
  - `FeeSchedule`: maker/taker bps, flat broker commission, minimum fee per order, and explicit `fee_source` (`estimated_schedule` vs `provider_reported`).
  - `SlippageConfig`: `fixed_bps`, `percentage`, `spread_based`, and `volume_sensitive` (falls back to `fixed_bps` when volume is missing).
  - `FinancingConfig`: optional crypto 8h funding, forex daily swap, equity short borrow, and futures rollover costs (only applied when `financing_data_available=True`).

---

## 4. Performance Metrics Definitions (`PerformanceAnalyticsEngine`)

- **Win Rate (%)**: $\text{winning\_trades} / \text{total\_trades} \times 100$
- **Profit Factor**: $\text{gross\_profit} / \text{gross\_loss}$ (`None` when $\text{gross\_loss} = 0$)
- **Expectancy**: $(\text{gross\_profit} - \text{gross\_loss}) / \text{total\_trades}$
- **Average R:R**: $\text{avg\_winning\_trade} / \text{avg\_losing\_trade}$ (`None` when either is $0$)
- **Max Drawdown (%)**: $\max_t ((\text{peak}_t - \text{equity}_t) / \text{peak}_t \times 100)$
- **Sharpe / Sortino / Calmar**: Annualized via $\sqrt{\text{periods\_per\_year}}$; suppressed (`None`) when observations are below `min_risk_metric_observations` (default `5`).

---

## 5. Walk-Forward & Optimization Methodology

- **Walk-Forward (`WalkForwardValidator`)**: Supports `rolling` and `expanding` windows with strict chronological separation (`train` -> `validation` -> unseen `out_of_sample`). Parameters are selected only on `train`, validated on `validation`, and frozen before `out_of_sample` evaluation.
- **Overfitting Detection**: Flags `large_train_to_test_deterioration`, `unstable_parameter_selection`, `very_low_trade_count`, `excessive_parameter_sensitivity`, and `narrow_period_dependency`, assigning `ValidationStatus` (`INSUFFICIENT_DATA`, `FAILED_VALIDATION`, `WEAK_GENERALIZATION`, `PROMISING_BUT_UNVERIFIED`, `PASSED_CONFIGURED_VALIDATION`).
- **Controlled Optimization (`StrategyResearchEngine`)**: Supports grid and seeded random search with parameter constraints, risk-adjusted objectives (`RISK_ADJUSTED_RETURN`, `EXPECTANCY`, `PROFIT_FACTOR`, `RETURN_WITH_DD_LIMIT`), `min_trades`/`max_drawdown_pct` filters, seeded `run_monte_carlo()` trade-order resampling, and `MultipleTestingRecord` selection-bias warnings (`> 20` configurations).

---

## 6. Known Limitations

- OHLCV bars do not contain historical bid/ask quotes or tick-level intrabar order; spread and slippage are model estimates.
- Monte Carlo trade-order resampling assumes independent trade outcomes and does not predict future market behavior.
- Single-symbol historical datasets do not eliminate survivorship or selection bias.

---

## 7. Windows PowerShell Examples

```powershell
# Run the full Phase 19 backtesting & research unit test suite
.\.venv\Scripts\pytest.exe tests\unit\test_historical_backtest_phase19_1.py tests\unit\test_execution_simulation_phase19_2.py tests\unit\test_performance_analytics_phase19_3.py tests\unit\test_walk_forward_phase19_4.py tests\unit\test_research_optimization_phase19_5.py tests\unit\test_unified_research_phase19_6.py -q

# Invoke unified strategy research through SkillEngineInterface
.\.venv\Scripts\python.exe -c "from trademind.intelligence.skill_interface import SkillEngineInterface; s = SkillEngineInterface(); print(s.ALLOWED_TOOLS)"
```
