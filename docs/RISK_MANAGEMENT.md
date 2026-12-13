# Risk Management Guide

Risk controls are enforced in `trademind.intelligence.signals.RiskManagementEngine`
via `RiskPolicy` and `InstrumentSpec`:

- **Configurable Limits (`RiskPolicy`)**:
  - `max_risk_per_trade_pct` (default `1.0%`)
  - `max_exposure_pct` (default `100.0%`)
  - `max_daily_loss_pct` (default `3.0%`)
  - `max_drawdown_pct` (default `10.0%`)
  - `max_portfolio_risk_pct` (default `5.0%`)
  - `max_correlated_positions` (default `2`)
  - `min_risk_reward_ratio` (default `1.5`)
- **Asset-Class Sizing**:
  - Equities/Crypto: linear units adjusted for fees & slippage.
  - Futures: scaled by `contract_multiplier`.
  - Forex: scaled to `lots` via `pip_size` and `pip_value_per_lot`.
- **Volatility & Leverage**: Automatically halves position size (`0.5x`) in `HIGH_VOLATILITY` regimes or when `ATR% >= volatility_high_atr_pct`, and warns if estimated liquidation price is tighter than stop-loss.
