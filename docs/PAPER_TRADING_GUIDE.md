# Paper-Trading Validation Guide

TradeMind AI supports controlled forward paper trading using real market data
with `TRADEMIND_EXECUTION__MODE=paper` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false`.

## Commands
```powershell
# 1. Verify configured & public providers
python -m trademind doctor

# 2. Run 1 analysis-only paper-monitor cycle on Binance BTCUSDT 1h
python -m trademind paper --symbol BTCUSDT --market crypto --timeframe 1h --cycles 1

# 3. Run 1 cycle with simulated paper orders enabled
python -m trademind paper --symbol BTCUSDT --market crypto --timeframe 1h --cycles 1 --execute

# 4. Inspect persisted forward paper-trading performance
python -m trademind performance --state-dir data
```

State is persisted to `data/paper_state.json` and `data/signal_tracker.json` after each cycle.
Note: Monitoring runs only while `python -m trademind paper` is actively executing.
