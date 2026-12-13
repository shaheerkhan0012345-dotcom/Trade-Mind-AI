# Backtesting Guide

`BacktestEngine` (`trademind.execution.backtest`) provides causal historical
simulation and walk-forward out-of-sample testing:

```python
from trademind.core.models import OrderSide
from trademind.execution.backtest import BacktestConfig, BacktestEngine, BacktestOrderIntent

engine = BacktestEngine(BacktestConfig(initial_capital=100_000.0, fee_bps_per_side=5.0))
# Strategy receives only bars[:i+1]; fills occur at bars[i+1].open
```

- **Bias Prevention**:
  - Signals are evaluated on bar $t$ close and filled at bar $t+1$ open.
  - Stop-loss is checked before take-profit intrabar (conservative assumption).
  - Spread, fees, slippage, and volume-participation partial fill caps are modeled.
- **12 Performance Metrics**: `win_rate`, `profit_factor`, `expectancy`, `net_profit`, `gross_profit`, `gross_loss`, `max_drawdown_pct`, `sharpe_ratio`, `sortino_ratio`, `average_r_multiple`, `recovery_factor`, `trade_frequency_per_100_bars`.
