# Paper Trading Guide

`PaperTradingEngine` (`trademind.execution.paper`) simulates live execution
with virtual cash balances, fees, slippage, and automatic stop-loss / take-profit
triggers. Every record and portfolio report is explicitly marked `simulated=True`.

```python
from trademind.execution.paper import PaperTradingEngine

paper = PaperTradingEngine(initial_balance=100_000.0)
# paper.execute_signal(signal, quantity=10.0)
# paper.update_market_price("AAPL", 105.0)
# report = paper.portfolio_report()
```

Live trading remains **disabled by default** (`TRADEMIND_EXECUTION__MODE=paper`,
`TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false`).
