"""Phase 15.6 end-to-end conversational workflow, packaging, and security tests."""

from __future__ import annotations

import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts.install_skill import (
    install_skill,
    package_skill_zip,
    resolve_targets,
    validate_skill_package,
)

from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.intelligence.conversational_analysis import ConversationalMarketAnalyzer
from trademind.intelligence.conversational_signals import ConversationalSignalService
from trademind.intelligence.skill_router import parse_conversational_intent
from trademind.mcp import TradeMindToolInterface

REPO_ROOT = Path(__file__).resolve().parents[2]


class _E2EMarketAdapter:
    provider_name = "mock_e2e"

    def __init__(self, now: datetime) -> None:
        self._now = now

    def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 100) -> list[OHLCVBar]:
        step = timedelta(hours=4) if timeframe == Timeframe.H4 else timedelta(hours=1)
        bars: list[OHLCVBar] = []
        for i in range(min(limit, 45)):
            ts = self._now - step * (45 - i)
            base = 100.0 + i * 0.2
            bars.append(
                OHLCVBar(
                    symbol=symbol,
                    timeframe=timeframe,
                    timestamp=ts,
                    open=base,
                    high=base + 0.8,
                    low=base - 0.5,
                    close=base + 0.1,
                    volume=250.0 + i,
                    provider=self.provider_name,
                )
            )
        return bars


@pytest.mark.integration
def test_phase15_6_four_e2e_conversational_workflows(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    adapter = _E2EMarketAdapter(now)

    # Example 1: Analyze BTCUSDT on the 1-hour timeframe -> signal or NO_TRADE + recorded
    sig_svc = ConversationalSignalService(market_adapter=adapter, state_dir=tmp_path)
    ex1 = sig_svc.generate_signal_from_request("Analyze BTCUSDT on the 1-hour timeframe.", now=now)
    assert ex1.instrument == "BTCUSDT"
    assert ex1.market == AssetClass.CRYPTO.value
    assert ex1.timeframe == "1h"
    assert ex1.direction in ("BUY", "SELL", "NO_TRADE")
    assert ex1.signal_id is not None

    # Example 2: Analyze EURUSD on the 4-hour timeframe
    analyzer = ConversationalMarketAnalyzer(market_adapter=adapter)
    ex2 = analyzer.analyze_request("Analyze EURUSD on the 4-hour timeframe.", now=now)
    assert ex2.status in ("completed", "limited")
    assert ex2.analyses[0].instrument == "EUR/USD"
    assert ex2.analyses[0].market == AssetClass.FOREX.value
    assert ex2.analyses[0].timeframe == "4h"
    assert "finnhub" in ex2.parsed_request.resolved_requests[0].preferred_providers

    # Example 3: Why did TradeMind AI generate NO_TRADE?
    ex3 = sig_svc.explain_signal_request("Why did TradeMind AI generate NO_TRADE?", now=now)
    assert ex3.found is True
    assert ex3.signal_id == ex1.signal_id
    assert ex3.strategies_evaluated

    # Example 4: Show my paper positions.
    paper = PaperTradingEngine(initial_balance=100_000.0)
    paper.save_state(tmp_path / "paper_state.json")
    tools = TradeMindToolInterface(market_adapter=adapter, state_dir=tmp_path)
    acct = tools.get_paper_account()
    pos = tools.get_open_positions()
    assert acct["success"] is True
    assert acct["result"]["simulated"] is True
    assert acct["result"]["cash_balance"] == 100_000.0
    assert pos["success"] is True
    assert pos["result"]["positions"] == []


@pytest.mark.integration
def test_phase15_6_packaging_platforms_and_security(tmp_path: Path) -> None:
    # 1. Build & validate ZIP archive
    zip_path = tmp_path / "trademind-ai-skill.zip"
    package_skill_zip(REPO_ROOT, zip_path)
    assert validate_skill_package(zip_path) == []

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())

    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "TRADEMIND_EXECUTION__MODE=paper" in env_example
    assert "TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false" in env_example
    assert "trademind-ai/assets/.env.example" not in names
    assert all(
        Path(n).name != ".env" and not Path(n).name.startswith(".env.") and not n.endswith(".pyc")
        for n in names
    )

    # 2. Verify all platform targets resolve cleanly & install works
    for plat in ("claude", "codex", "antigravity", "gemini-cli"):
        targets = resolve_targets(plat, "project", tmp_path)
        assert len(targets) == 1
        install_skill(REPO_ROOT, targets[0])
        assert (targets[0] / "SKILL.md").is_file()

    # 3. Verify no live execution tool & no ambiguous approval
    assert "execute_live_order" not in TradeMindToolInterface.EXPOSED_TOOLS
    ambig = parse_conversational_intent("looks good, go ahead")
    assert ambig.explicit_approval is False
