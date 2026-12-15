"""Phase 17.6 end-to-end sandbox integration, negative workflow, and security tests."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from trademind.core.config import Settings
from trademind.core.exceptions import BrokerAdapterError, OrderValidationError, PaperTradingError
from trademind.core.models import (
    AssetClass,
    MarketRegime,
    OHLCVBar,
    OrderStatus,
    OrderType,
    Timeframe,
)
from trademind.execution.approval import ApprovalWorkflowStore, ReviewLifecycleState
from trademind.execution.brokers import (
    AlpacaBrokerAdapter,
    BinanceSpotTestnetAdapter,
    SandboxConnectionStatus,
    SandboxConnectivityService,
)
from trademind.execution.conversational_approval import ConversationalApprovalHandler
from trademind.execution.proposal_presenter import TradeProposalBuilder
from trademind.execution.sandbox import SandboxExecutionCoordinator
from trademind.intelligence.conversational_signals import ConversationalSignalService
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import (
    AnalysisRequest,
    DecisionReport,
    ReasoningBreakdown,
    RiskCalculation,
    ScenarioAnalysis,
    StrategyDefinition,
    StrategyEvaluationResult,
    TradeDecision,
    TradingStyle,
)


def _bars(now: datetime, count: int = 40) -> list[OHLCVBar]:
    return [
        OHLCVBar(
            symbol="AAPL",
            timeframe=Timeframe.H1,
            timestamp=now - timedelta(hours=count - i),
            open=195.0 + i * 0.1,
            high=196.0 + i * 0.1,
            low=194.5 + i * 0.1,
            close=195.5 + i * 0.1,
            volume=1000.0 + i,
            provider="mock_market",
        )
        for i in range(count)
    ]


class _MarketStub:
    provider_name = "mock_market"

    def __init__(self, bars: list[OHLCVBar]) -> None:
        self._bars = bars

    def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 100) -> list[OHLCVBar]:
        return self._bars[-limit:]


class _BuyPipelineStub:
    def run(self, request: AnalysisRequest, **kwargs: Any) -> DecisionReport:
        strat = StrategyDefinition(
            name="trend_following",
            category="trend",
            entry_conditions=["HTF & LTF aligned"],
            confirmation_rules=["ADX >= 20"],
            exit_conditions=["ATR target"],
            stop_loss_methodology="1.5x ATR",
            compatible_regimes=[MarketRegime.TRENDING_UP],
            risk_constraints=["R/R >= 1.5"],
            known_limitations=["Whipsaw in ranges"],
        )
        ev = StrategyEvaluationResult(
            strategy=strat,
            eligible=True,
            fit_score=0.85,
            direction=TradeDecision.LONG,
            matched_conditions=["ADX aligned"],
        )
        return DecisionReport(
            request=request,
            market_regime=MarketRegime.TRENDING_UP,
            scenarios=ScenarioAnalysis(
                bullish_scenario="Continuation above resistance.",
                bearish_scenario="Breakdown below swing low.",
                neutral_scenario="Consolidation.",
            ),
            preferred_strategy="trend_following",
            strategy_evaluations=[ev],
            decision=TradeDecision.LONG,
            evidence=["EMA(20) > EMA(50)"],
            indicators_calculated={"atr_14": 2.0, "rsi_14": 58.0},
            risk_assessment=RiskCalculation(
                max_risk_dollars=1000.0,
                suggested_entry=200.0,
                suggested_stop_loss=195.0,
                estimated_risk_reward=2.0,
            ),
            reasoning=ReasoningBreakdown(observed_facts=["40 closed 1h bars."]),
        )


def _sig(
    sid: str,
    *,
    now: datetime,
    size: float = 5.0,
    direction: TradeDecision = TradeDecision.LONG,
    expiry_h: float = 4.0,
) -> StructuredTradeSignal:
    is_t = direction != TradeDecision.NO_TRADE
    return StructuredTradeSignal(
        signal_id=sid,
        asset="AAPL",
        exchange_or_provider="alpaca_paper",
        market_type=AssetClass.EQUITY,
        direction=direction,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=200.0 if is_t else None,
        stop_loss=195.0 if is_t else None,
        take_profit_1=210.0 if is_t else None,
        risk_reward=2.0 if is_t else None,
        position_size=size if is_t else 0.0,
        risk_amount=25.0 if is_t else 0.0,
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=expiry_h),
        confidence_assessment=ConfidenceAssessment(
            score=0.75 if is_t else 0.0,
            tier=ConfidenceTier.MODERATE if is_t else ConfidenceTier.NONE,
        ),
        strategy_name="trend_following",
    )


@pytest.mark.integration
def test_phase17_6_16_step_sandbox_e2e_mocked(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)

    # Steps 1-4: Conversational market analysis -> deterministic BUY fixture
    sig_svc = ConversationalSignalService(
        market_adapter=_MarketStub(_bars(now)),
        state_dir=tmp_path,
        pipeline=_BuyPipelineStub(),  # type: ignore[arg-type]
    )
    sig_resp = sig_svc.generate_signal_from_request("Analyze AAPL on 1h.", now=now)
    assert sig_resp.direction == "BUY"
    assert sig_resp.signal_id is not None

    # Steps 5-7: Proposal built -> PENDING_REVIEW
    struct_sig = _sig(sig_resp.signal_id, now=now)
    detailed = TradeProposalBuilder().build(
        struct_sig,
        reference_price=200.0,
        account_balance=100_000.0,
        available_balance=100_000.0,
        now=now,
    )
    assert detailed.status == "PENDING REVIEW"

    approvals_path = tmp_path / "approvals.json"
    handler = ConversationalApprovalHandler(approvals_path)
    handler.store.create_proposal(
        struct_sig,
        reference_price=200.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )

    # Steps 8-9: Explicit approval persisted
    app_res = handler.handle(f"Approve {struct_sig.signal_id} for sandbox execution.", now=now)
    assert app_res.success is True
    assert app_res.proposal is not None and app_res.proposal.state == ReviewLifecycleState.APPROVED

    # Steps 10-15: Mocked Alpaca Paper submit, status verify, fills, and position reconciliation
    def alpaca_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v2/account":
            return httpx.Response(
                200,
                json={
                    "id": "sbx-1",
                    "status": "ACTIVE",
                    "currency": "USD",
                    "cash": "100000",
                    "buying_power": "100000",
                    "equity": "100000",
                },
            )
        if req.url.path == "/v2/positions":
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": "AAPL",
                        "qty": "5",
                        "side": "long",
                        "avg_entry_price": "200.0",
                        "current_price": "201.0",
                        "unrealized_pl": "5.0",
                    }
                ],
            )
        if req.method == "POST" and req.url.path == "/v2/orders":
            return httpx.Response(
                200,
                json={
                    "id": "alp-e2e-1",
                    "client_order_id": struct_sig.signal_id,
                    "symbol": "AAPL",
                    "status": "accepted",
                    "filled_qty": "0",
                },
            )
        if req.method == "GET" and req.url.path == "/v2/orders/alp-e2e-1":
            return httpx.Response(
                200,
                json={
                    "id": "alp-e2e-1",
                    "client_order_id": struct_sig.signal_id,
                    "symbol": "AAPL",
                    "status": "filled",
                    "filled_qty": "5",
                    "filled_avg_price": "200.0",
                },
            )
        if req.url.path == "/v2/account/activities/FILL":
            return httpx.Response(
                200,
                json=[{"id": "fill-e2e-1", "symbol": "AAPL", "qty": "5", "price": "200.0"}],
            )
        return httpx.Response(404)

    broker = AlpacaBrokerAdapter(
        api_key="ak",
        api_secret="as",
        paper=True,
        read_only=False,
        transport=httpx.MockTransport(alpaca_handler),
    )
    sbx_path = tmp_path / "sandbox_orders.json"
    coord = SandboxExecutionCoordinator(sbx_path)
    rec = coord.execute_approved_signal(
        struct_sig.signal_id,
        approval_store=handler.store,
        broker=broker,
        current_price=200.0,
        market_data_timestamp=now,
        order_type=OrderType.MARKET,
        now=now,
    )
    assert rec.status == OrderStatus.FILLED
    synced = coord.sync_order_status(struct_sig.signal_id, broker=broker, now=now)
    assert len(synced.fills) == 1

    reconcile = coord.reconcile_positions(broker=broker, now=now)
    assert reconcile.in_sync is True
    assert reconcile.matched == ["AAPL"]

    # Step 16: Persistence & restart recovery do not duplicate orders
    reloaded = ApprovalWorkflowStore(approvals_path)
    rec_report = reloaded.recover_on_restart(sandbox_coordinator=coord, now=now)
    assert rec_report.completed_or_rejected_count >= 1
    assert len(coord.list_execution_audits(struct_sig.signal_id)) == 1
    broker.disconnect()


@pytest.mark.integration
def test_phase17_6_negative_workflows_and_security(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    coord = SandboxExecutionCoordinator(tmp_path / "sandbox.json")
    cfg = Settings(_env_file=None)
    assert cfg.execution.mode == "paper"
    assert cfg.execution.live_trading_enabled is False

    # 1. Production endpoints & non-sandbox broker rejected
    with pytest.raises(BrokerAdapterError):
        AlpacaBrokerAdapter(
            api_key="ak", api_secret="as", paper=True, base_url="https://api.alpaca.markets"
        )
    with pytest.raises(BrokerAdapterError):
        BinanceSpotTestnetAdapter(api_key="bk", api_secret="bs", base_url="https://api.binance.com")

    class _NonSandbox:
        is_sandbox = False

    with pytest.raises(BrokerAdapterError, match="non-sandbox"):
        coord.verify_sandbox_environment(_NonSandbox())

    # 2. Account unavailable rejected
    def down_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=req)

    down_broker = AlpacaBrokerAdapter(
        api_key="ak",
        api_secret="as",
        paper=True,
        read_only=False,
        transport=httpx.MockTransport(down_handler),
    )
    store.create_proposal(
        _sig("SIG-DOWN", now=now),
        reference_price=200.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-DOWN", mode="sandbox", now=now)
    with pytest.raises(BrokerAdapterError):
        coord.execute_approved_signal(
            "SIG-DOWN",
            approval_store=store,
            broker=down_broker,
            current_price=200.0,
            market_data_timestamp=now,
            now=now,
        )
    down_broker.disconnect()

    # 3. Uncertain EXECUTION_REQUESTED on restart reconciled as FAILED (never auto-resubmitted)
    store.create_proposal(
        _sig("SIG-UNC", now=now + timedelta(minutes=1)),
        reference_price=200.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-UNC", mode="sandbox", now=now)
    store.transition_state("SIG-UNC", ReviewLifecycleState.EXECUTION_REQUESTED, now=now)
    rec = store.recover_on_restart(sandbox_coordinator=coord, now=now)
    assert rec.reconciled_failed == ["SIG-UNC"]

    # 4. NO_TRADE and corrupted store blocked
    with pytest.raises(OrderValidationError):
        store.create_proposal(
            _sig("SIG-NT", direction=TradeDecision.NO_TRADE, now=now),
            reference_price=200.0,
            account_equity=100_000.0,
            available_balance=100_000.0,
            data_freshness="fresh_verified",
            now=now,
        )
    bad_path = tmp_path / "corrupt_approvals.json"
    bad_path.write_text("{bad_json", encoding="utf-8")
    with pytest.raises(PaperTradingError):
        ApprovalWorkflowStore(bad_path)


@pytest.mark.integration
@pytest.mark.skipif(
    os.getenv("TRADEMIND_RUN_LIVE_TESTS") != "1",
    reason="Set TRADEMIND_RUN_LIVE_TESTS=1 with sandbox credentials to run live sandbox checks",
)
def test_phase17_6_live_sandbox_connectivity_when_configured() -> None:
    cfg = Settings()
    svc = SandboxConnectivityService()
    rep = svc.check_provider(cfg.execution.sandbox_broker, cfg.execution)
    assert rep.status in (
        SandboxConnectionStatus.CONNECTED,
        SandboxConnectionStatus.MISSING_CREDENTIALS,
    )
