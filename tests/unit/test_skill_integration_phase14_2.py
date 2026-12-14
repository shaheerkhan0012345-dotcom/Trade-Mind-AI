"""Deterministic tests for Phase 14.2 Conversational AI Skill Integration."""

from __future__ import annotations

import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts.install_skill import install_skill, package_skill_zip, resolve_targets

from trademind.cli import main as cli_main
from trademind.core.exceptions import TradeMindError
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.skill_router import (
    ConversationalIntent,
    parse_conversational_intent,
)
from trademind.mcp.tools import TradeMindMCPTools


def _sample_bars(symbol: str, tf: Timeframe, now: datetime) -> list[OHLCVBar]:
    offsets = [0, 2, 4, 2, 1, 3, 6, 4, 3, 5, 8, 6, 5, 7, 10]
    step = timedelta(minutes=15) if tf == Timeframe.M15 else timedelta(hours=1)
    start = now - step * 45
    return [
        OHLCVBar(
            symbol=symbol,
            timeframe=tf,
            timestamp=start + step * i,
            open=100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0,
            high=102.5 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0,
            low=99.5 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0,
            close=101.5 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0,
            volume=2000.0,
        )
        for i in range(45)
    ]


@pytest.mark.unit
def test_conversational_intent_parsing_all_patterns() -> None:
    p1 = parse_conversational_intent("Analyze Bitcoin.")
    assert p1.intent == ConversationalIntent.ANALYZE_INSTRUMENT
    assert p1.instruments == ["BTCUSDT"]
    assert p1.market_category == AssetClass.CRYPTO
    assert p1.live_authorization_inferred is False

    p2 = parse_conversational_intent("Analyze BTCUSDT on the 15-minute timeframe.")
    assert p2.intent == ConversationalIntent.ANALYZE_INSTRUMENT
    assert p2.instruments == ["BTCUSDT"]
    assert p2.timeframe == Timeframe.M15

    p3 = parse_conversational_intent("Find trading opportunities in forex.")
    assert p3.intent == ConversationalIntent.SCAN_MARKET
    assert p3.market_category == AssetClass.FOREX

    p4 = parse_conversational_intent("Compare BTC and ETH.")
    assert p4.intent == ConversationalIntent.COMPARE_INSTRUMENTS
    assert p4.instruments == ["BTCUSDT", "ETHUSDT"]

    p5 = parse_conversational_intent("Analyze gold.")
    assert p5.intent == ConversationalIntent.ANALYZE_INSTRUMENT
    assert p5.instruments == ["GC"]
    assert p5.market_category == AssetClass.COMMODITY

    p6 = parse_conversational_intent("Explain why the latest signal is NO_TRADE.")
    assert p6.intent == ConversationalIntent.EXPLAIN_LATEST_SIGNAL

    p7 = parse_conversational_intent("Show my current paper positions.")
    assert p7.intent == ConversationalIntent.SHOW_PAPER_POSITIONS

    p8 = parse_conversational_intent("Explain the risks of this proposed trade.")
    assert p8.intent == ConversationalIntent.EXPLAIN_TRADE_RISK

    # Ambiguous / missing instrument asks clarification instead of guessing
    p_amb = parse_conversational_intent("Analyze something")
    assert p_amb.intent == ConversationalIntent.CLARIFICATION_NEEDED
    assert p_amb.needs_clarification is True
    assert p_amb.clarification_question


@pytest.mark.unit
def test_mcp_tools_validation_11_section_response_and_paper_ops(tmp_path: Path) -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)

    class StubAdapter:
        provider_name = "stub_binance"

        def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 100):
            return _sample_bars(symbol, timeframe, now)

    tools = TradeMindMCPTools(market_adapter=StubAdapter())

    # Invalid arguments rejected
    with pytest.raises(TradeMindError, match="Invalid instrument symbol"):
        tools.get_historical_candles("bad symbol!!", "1h")
    with pytest.raises(TradeMindError, match="Invalid timeframe"):
        tools.get_historical_candles("BTCUSDT", "99h")
    with pytest.raises(TradeMindError, match="limit must be between"):
        tools.get_historical_candles("BTCUSDT", "1h", limit=5000)
    with pytest.raises(TradeMindError, match="Invalid market category"):
        tools.evaluate_strategies_and_signal("BTCUSDT", market="real_estate")
    with pytest.raises(TradeMindError, match="Invalid account_equity"):
        tools.evaluate_strategies_and_signal("BTCUSDT", max_risk_pct=99.0)

    # 11-section response
    resp = tools.evaluate_strategies_and_signal(
        "BTCUSDT", market="crypto", timeframe="15m", now=now
    )
    for key in (
        "market_and_instrument",
        "data_timestamp_and_freshness",
        "market_condition",
        "relevant_technical_evidence",
        "news_and_event_context",
        "strategy_evaluations",
        "signal",
        "entry_and_invalidation",
        "stop_loss_and_targets",
        "position_sizing_and_risk",
        "reasons_and_limitations",
    ):
        assert key in resp

    # Isolated simulated paper execution + portfolio + performance
    exec_res = tools.execute_paper_signal(
        "BTCUSDT", market="crypto", timeframe="1h", state_dir=str(tmp_path), now=now
    )
    assert exec_res["simulated"] is True
    port = tools.get_paper_portfolio(state_dir=str(tmp_path))
    assert port["simulated"] is True
    assert port["latest_signal"] is not None
    perf = tools.get_performance_summary(state_dir=str(tmp_path))
    assert perf["total_signals"] == 1


@pytest.mark.unit
def test_skill_cli_routing_and_platform_packaging(tmp_path: Path) -> None:
    assert (
        cli_main(
            [
                "skill",
                "--query",
                "Show my current paper positions.",
                "--state-dir",
                str(tmp_path),
                "--offline",
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "skill",
                "--query",
                "Explain why the latest signal is NO_TRADE.",
                "--state-dir",
                str(tmp_path),
                "--offline",
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "skill",
                "--query",
                "Explain the risks of this proposed trade.",
                "--state-dir",
                str(tmp_path),
                "--offline",
            ]
        )
        == 0
    )
    assert cli_main(["skill", "--query", "Analyze gold.", "--offline"]) == 0
    assert cli_main(["skill", "--query", "Help me", "--offline"]) == 0

    # Platform packaging & installation
    repo_root = Path(__file__).resolve().parents[2]
    targets = resolve_targets("all", "project", tmp_path)
    assert len(targets) == 3  # antigravity/gemini-cli share .gemini/skills, plus claude and codex

    install_dest = tmp_path / ".claude" / "skills" / "trademind-ai"
    install_skill(repo_root, install_dest)
    assert (install_dest / "SKILL.md").is_file()
    assert (install_dest / "knowledge" / "README.md").is_file()
    assert (install_dest / "rules" / "README.md").is_file()

    zip_path = tmp_path / "dist" / "trademind.zip"
    package_skill_zip(repo_root, zip_path)
    assert zip_path.is_file()
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
        assert "trademind-ai/SKILL.md" in names
        assert "trademind-ai/knowledge/README.md" in names
