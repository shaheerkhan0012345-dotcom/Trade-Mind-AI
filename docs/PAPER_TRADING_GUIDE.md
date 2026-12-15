# Paper-Trading & Validation Guide

`PaperTradingEngine` (`trademind.execution.paper`) simulates execution with virtual cash balances, fees, slippage, and automatic stop-loss / take-profit triggers. Every record and portfolio report is explicitly marked `simulated=True`.

Live trading remains **disabled by default** (`TRADEMIND_EXECUTION__MODE=paper`, `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false`).

## Python API Example
```python
from trademind.execution.paper import PaperTradingEngine

paper = PaperTradingEngine(initial_balance=100_000.0)
# paper.execute_signal(signal, quantity=10.0)
# paper.update_market_price("AAPL", 105.0)
# report = paper.portfolio_report()
```

## CLI Commands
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
