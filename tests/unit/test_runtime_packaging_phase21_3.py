"""Unit tests for Phase 21.3: Python Runtime, Health Check, and Tool Packaging."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from trademind.core.models import AssetClass, Timeframe
from trademind.core.runtime import check_runtime_health, initialize_runtime_storage
from trademind.execution.approval import ApprovalWorkflowStore
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle
from trademind.knowledge.loader import FileSystemKnowledgeRepository
from trademind.mcp.interface import TradeMindToolInterface


def test_runtime_storage_and_health_check_separated_from_providers(tmp_path: Path) -> None:
    state_dir = initialize_runtime_storage(tmp_path / "data")
    assert (state_dir / "backtests").is_dir()
    assert (state_dir / "research").is_dir()
    assert (state_dir / "reproducibility").is_dir()

    health = check_runtime_health(state_dir=state_dir)
    assert health.runtime_ready is True
    assert health.config_loaded is True
    assert health.storage_available is True
    assert health.required_modules_available is True
    assert health.execution_mode == "paper"
    assert health.live_trading_enabled is False


def test_mcp_tool_interface_runtime_health_backtests_and_execution_gate(tmp_path: Path) -> None:
    state_dir = tmp_path / "data"
    initialize_runtime_storage(state_dir)
    iface = TradeMindToolInterface(state_dir=state_dir)

    assert "get_runtime_health" in iface.EXPOSED_TOOLS
    assert "submit_approved_paper_order" in iface.EXPOSED_TOOLS
    assert "get_backtest_results" in iface.EXPOSED_TOOLS

    h_res = iface.get_runtime_health()
    assert h_res["success"] is True
    assert h_res["result"]["runtime_ready"] is True

    bt_list = iface.get_backtest_results()
    assert bt_list["success"] is True
    assert bt_list["result"]["count"] == 0

    # Invalid input rejected cleanly
    bad_px = iface.submit_approved_paper_order("SIG-1", current_price=-5.0)
    assert bad_px["success"] is False

    # ExecutionGate blocks unapproved signal, allows approved signal
    now = datetime.now(tz=UTC)
    store = ApprovalWorkflowStore(state_dir / "signal_approvals.json")
    sig = StructuredTradeSignal(
        signal_id="SIG-RT1",
        asset="BTCUSDT",
        exchange_or_provider="binance",
        market_type=AssetClass.CRYPTO,
        direction=TradeDecision.LONG,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=95000.0,
        stop_loss=94000.0,
        take_profit_1=97000.0,
        risk_reward=2.0,
        position_size=0.5,
        risk_amount=500.0,
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=4),
        confidence_assessment=ConfidenceAssessment(score=0.75, tier=ConfidenceTier.MODERATE),
        strategy_name="trend_following",
    )
    store.create_proposal(
        sig,
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )

    blocked = iface.submit_approved_paper_order(
        "SIG-RT1", current_price=95000.0, market_data_timestamp=now.isoformat()
    )
    assert blocked["success"] is True
    assert blocked["result"]["allowed"] is False

    store.approve("SIG-RT1", now=now)
    allowed = iface.submit_approved_paper_order(
        "SIG-RT1", current_price=95000.0, market_data_timestamp=now.isoformat()
    )
    assert allowed["success"] is True
    assert allowed["result"]["allowed"] is True


def test_knowledge_repository_portability_env_override(monkeypatch: object) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.setenv("TRADEMIND_SKILL_ROOT", str(repo_root))  # type: ignore[attr-defined]
    repo = FileSystemKnowledgeRepository()
    assert len(repo.list_modules()) == 25
