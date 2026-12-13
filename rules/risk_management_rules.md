# Risk Management Rules (Layer 1)

1. **Mandatory Stop-Loss**: Every directional order and signal must define an explicit stop-loss (`require_stop_loss = true`).
2. **Per-Trade Risk Cap**: Default `max_risk_per_trade_pct = 1.0%` of account equity, adjusted for fees, slippage, and asset-class contract/lot specs.
3. **Daily & Drawdown Circuit Breakers**: Halt new entries when `daily_pnl_pct <= -max_daily_loss_pct` (default `-3.0%`) or `current_drawdown_pct >= max_drawdown_pct` (default `10.0%`).
4. **No Martingale & No Hidden Leverage**: Never double down after losses; disclose explicit leverage, margin, and liquidation price when `leverage > 1.0`.
5. **Safe Execution Default**: Default to `paper` mode with `live_trading_enabled = false`. Live execution requires explicit authorization, confirmation, and kill-switch support.
