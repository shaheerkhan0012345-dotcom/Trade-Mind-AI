# Quickstart Guide

## 1. Install Python Environment
```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux:        source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

## 2. Run a Full Analysis & Signal Example (Simulated Bars)
```python
from datetime import UTC, datetime, timedelta
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.signals import InstrumentSpec, PortfolioState, TradeSignalGenerator, render_signal_markdown
from trademind.intelligence.strategy import AccountConstraints, AnalysisRequest, CentralIntelligenceEngine, TradingStyle

base = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
bars = [
    OHLCVBar(
        symbol="BTCUSDT",
        timeframe=Timeframe.H1,
        timestamp=base + timedelta(hours=i),
        open=100.0 + i,
        high=102.0 + i,
        low=99.5 + i,
        close=101.2 + i,
        volume=1500.0,
    )
    for i in range(35)
]

req = AnalysisRequest(
    symbol="BTCUSDT",
    market=AssetClass.CRYPTO,
    trading_style=TradingStyle.INTRADAY,
    timeframe=Timeframe.H1,
    account=AccountConstraints(account_equity=100_000.0, max_risk_per_trade_pct=1.0),
    analysis_date=bars[-1].timestamp + timedelta(hours=1),
)
decision = CentralIntelligenceEngine().run(req, ltf_bars=bars)
signal = TradeSignalGenerator().generate_from_decision(
    decision,
    spec=InstrumentSpec(symbol="BTCUSDT", asset_class=AssetClass.CRYPTO),
    portfolio=PortfolioState(account_equity=100_000.0),
    exchange_or_provider="simulated_example",
)
print(render_signal_markdown(signal))
```

## 3. Install as an AI Agent Skill
```bash
python scripts/install_skill.py --platform antigravity --scope project
# Or package a ZIP for Claude.ai:
python scripts/install_skill.py --package-zip dist/trademind-ai-skill.zip
```
