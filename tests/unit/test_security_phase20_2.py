"""Unit tests for Phase 20.2: Security, Credentials, Redaction, and Permission Protection."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.exceptions import OrderValidationError, TradeMindError
from trademind.core.logging import SecretRedactionFilter
from trademind.core.models import AssetClass, Timeframe
from trademind.core.security import REDACTED, redact_secrets, redact_value
from trademind.execution.approval import ApprovalWorkflowStore
from trademind.execution.gate import ExecutionGate
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.skill_interface import SkillEngineInterface
from trademind.intelligence.skill_router import validate_tool_symbol
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


def test_centralized_secret_redaction_in_logs_exceptions_and_tools() -> None:
    sample = (
        "Authorization: Bearer super_secret_jwt_12345 "
        "api_key=my_binance_key_999 APCA-API-SECRET-KEY=alpaca_sec_888"
    )
    cleaned = redact_secrets(sample)
    assert "super_secret_jwt_12345" not in cleaned
    assert "my_binance_key_999" not in cleaned
    assert "alpaca_sec_888" not in cleaned
    assert REDACTED in cleaned

    # Dictionary recursive redaction
    payload = {
        "headers": {"X-MBX-APIKEY": "raw_key_123", "Authorization": "Bearer tok_abc"},
        "nested": [{"password": "pw_xyz", "safe": "BTCUSDT"}],
    }
    red_payload = redact_value(payload)
    assert red_payload["headers"]["X-MBX-APIKEY"] == REDACTED
    assert red_payload["headers"]["Authorization"] == REDACTED
    assert red_payload["nested"][0]["password"] == REDACTED
    assert red_payload["nested"][0]["safe"] == "BTCUSDT"

    # SecretRedactionFilter works even without explicit secrets list
    flt = SecretRedactionFilter()
    rec = logging.LogRecord(
        name="trademind.test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Failed request with Bearer secret_token_xyz and api_key=abc12345",
        args=(),
        exc_info=None,
    )
    assert flt.filter(rec) is True
    assert "secret_token_xyz" not in rec.getMessage()
    assert "abc12345" not in rec.getMessage()

    # TradeMindError and SkillEngineInterface._error_response redact secrets
    err = TradeMindError(
        "Auth failed for Bearer secret_bearer_999",
        context={"api_secret": "very_secret_val", "symbol": "BTCUSDT"},
    )
    assert "secret_bearer_999" not in str(err)
    assert "very_secret_val" not in str(err)
    resp = SkillEngineInterface._error_response("get_market_data", err, requested="BTCUSDT")
    assert resp.error is not None
    assert "secret_bearer_999" not in str(resp.error)
    assert "very_secret_val" not in str(resp.error)


def test_tool_interface_permission_boundaries_and_input_validation() -> None:
    skill = SkillEngineInterface()

    # Arbitrary/disallowed tool rejected
    for bad_tool in ("eval", "exec", "os.system", "run_shell", "__import__"):
        resp = skill.dispatch(bad_tool)
        assert resp.success is False
        assert resp.error is not None
        assert resp.error["type"] == "DisallowedToolError"

    # Symbol injection rejected
    for bad_sym in ("BTCUSDT; rm -rf /", "$(whoami)", "`id`", "BTCUSDT && echo hi"):
        with pytest.raises((ValueError, TradeMindError)):
            validate_tool_symbol(bad_sym)

    # Unsupported market rejected safely without raising unhandled exception
    bad_mkt = skill.dispatch("run_unified_analysis", symbol="BTCUSDT", market="invalid_mkt")
    assert bad_mkt.success is False
    assert bad_mkt.error is not None

    # .env.example contains no live GitHub PATs or AWS keys
    env_example = Path(".env.example").read_text(encoding="utf-8")
    assert "ghp_" not in env_example
    assert "github_pat_" not in env_example


def _sig(
    signal_id: str,
    *,
    now: datetime,
    direction: TradeDecision = TradeDecision.LONG,
    expiry_hours: float = 4.0,
) -> StructuredTradeSignal:
    return StructuredTradeSignal(
        signal_id=signal_id,
        asset="BTCUSDT",
        exchange_or_provider="binance",
        market_type=AssetClass.CRYPTO,
        direction=direction,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=95000.0 if direction != TradeDecision.NO_TRADE else None,
        stop_loss=94000.0 if direction != TradeDecision.NO_TRADE else None,
        take_profit_1=97000.0 if direction != TradeDecision.NO_TRADE else None,
        risk_reward=2.0 if direction != TradeDecision.NO_TRADE else None,
        position_size=0.5 if direction != TradeDecision.NO_TRADE else 0.0,
        risk_amount=500.0 if direction != TradeDecision.NO_TRADE else 0.0,
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=expiry_hours),
        confidence_assessment=ConfidenceAssessment(
            score=0.75 if direction != TradeDecision.NO_TRADE else 0.0,
            tier=ConfidenceTier.MODERATE
            if direction != TradeDecision.NO_TRADE
            else ConfidenceTier.NONE,
        ),
        strategy_name="trend_following",
    )


def test_execution_authorization_tampering_expiry_and_reuse(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    paper = PaperTradingEngine(initial_balance=100_000.0)
    gate = ExecutionGate(store)

    # 1. NO_TRADE cannot enter executable approval lifecycle
    with pytest.raises((ValueError, OrderValidationError)):
        store.create_proposal(
            _sig("SIG-NT", now=now, direction=TradeDecision.NO_TRADE),
            reference_price=95000.0,
            account_equity=100_000.0,
            available_balance=100_000.0,
            data_freshness="fresh_verified",
            now=now,
        )

    # 2. Rejected proposal cannot execute
    store.create_proposal(
        _sig("SIG-REJ", now=now),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.reject("SIG-REJ", reason="Too risky", now=now)
    rej_res = gate.execute_paper(
        "SIG-REJ", paper_engine=paper, current_price=95000.0, market_data_timestamp=now, now=now
    )
    assert rej_res.allowed is False

    # 3. Expired approval cannot execute
    store.create_proposal(
        _sig("SIG-EXP", now=now, expiry_hours=1.0),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-EXP", now=now)
    exp_res = gate.execute_paper(
        "SIG-EXP",
        paper_engine=paper,
        current_price=95000.0,
        market_data_timestamp=now + timedelta(hours=2),
        now=now + timedelta(hours=2),
    )
    assert exp_res.allowed is False

    # 4. Tampered/modified proposal after approval is blocked
    prop = store.create_proposal(
        _sig("SIG-TAMPER", now=now),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-TAMPER", now=now)
    prop.proposed_order.position_size = 999.0  # Tamper without updating hash
    tamper_res = gate.execute_paper(
        "SIG-TAMPER",
        paper_engine=paper,
        current_price=95000.0,
        market_data_timestamp=now,
        now=now,
    )
    assert tamper_res.allowed is False

    # 5. Valid approval executes once and cannot be reused
    store.create_proposal(
        _sig("SIG-ONCE", now=now),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-ONCE", now=now)
    ok1 = gate.execute_paper(
        "SIG-ONCE", paper_engine=paper, current_price=95000.0, market_data_timestamp=now, now=now
    )
    assert ok1.allowed is True
    ok2 = gate.execute_paper(
        "SIG-ONCE", paper_engine=paper, current_price=95000.0, market_data_timestamp=now, now=now
    )
    assert ok2.allowed is False
