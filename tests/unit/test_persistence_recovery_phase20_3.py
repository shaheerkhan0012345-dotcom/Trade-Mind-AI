"""Unit tests for Phase 20.3: Data Integrity, Persistence, Migration, and Recovery."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.models import AssetClass, Timeframe
from trademind.core.persistence import (
    CURRENT_SCHEMA_VERSION,
    BackupManager,
    PersistenceError,
    atomic_write_text,
    migrate_versioned_dict,
    safe_read_json,
)
from trademind.execution.approval import ApprovalWorkflowStore, ReviewLifecycleState
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


def test_atomic_write_corruption_fallback_and_migration(tmp_path: Path) -> None:
    target = tmp_path / "state.json"
    atomic_write_text(target, json.dumps({"schema_version": 1, "val": "first"}))
    atomic_write_text(target, json.dumps({"schema_version": 1, "val": "second"}))

    # Corrupt primary file -> safe_read_json falls back to .bak ("first")
    target.write_text("{CORRUPTED_JSON", encoding="utf-8")
    recovered = safe_read_json(target, fallback_to_backup=True)
    assert recovered["val"] == "first"

    # Corrupt backup too -> raises PersistenceError explicitly
    target.with_suffix(".json.bak").write_text("{ALSO_BAD", encoding="utf-8")
    with pytest.raises(PersistenceError):
        safe_read_json(target, fallback_to_backup=True)

    # Migration v0 -> v1
    legacy = {"symbol": "BTCUSDT"}
    upgraded = migrate_versioned_dict(
        legacy,
        expected_version=CURRENT_SCHEMA_VERSION,
        migrators={0: lambda d: {**d, "migrated": True}},
    )
    assert upgraded["schema_version"] == 1
    assert upgraded["migrated"] is True

    # Incompatible future schema fails closed
    with pytest.raises(PersistenceError):
        migrate_versioned_dict({"schema_version": 99}, expected_version=1)


def test_backup_validation_corruption_detection_and_restore(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "paper_state.json").write_text('{"cash": 100000}', encoding="utf-8")
    (data_dir / "secrets.json").write_text('{"api_key": "do_not_copy"}', encoding="utf-8")

    bak_dir = tmp_path / "backup"
    mgr = BackupManager()
    manifest = mgr.create_backup(data_dir, bak_dir)
    assert "paper_state.json" in manifest.files_sha256
    assert "secrets.json" not in manifest.files_sha256
    assert not (bak_dir / "secrets.json").exists()

    # Valid backup passes validation and restores after primary deletion
    mgr.validate_backup(bak_dir)
    (data_dir / "paper_state.json").unlink()
    mgr.restore_backup(bak_dir, data_dir)
    assert json.loads((data_dir / "paper_state.json").read_text(encoding="utf-8"))["cash"] == 100000

    # Tampering backup file triggers SHA-256 corruption detection
    (bak_dir / "paper_state.json").write_text('{"cash": 99999999}', encoding="utf-8")
    with pytest.raises(PersistenceError):
        mgr.validate_backup(bak_dir)


def test_concurrent_atomic_writes_and_restart_recovery(tmp_path: Path) -> None:
    conc_path = tmp_path / "concurrent.json"

    def _write_idx(idx: int) -> None:
        atomic_write_text(conc_path, json.dumps({"idx": idx}))

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(_write_idx, range(30)))

    parsed = safe_read_json(conc_path)
    assert isinstance(parsed["idx"], int)

    # ApprovalWorkflowStore restart recovery: pending preserved, expired expired, audit kept
    now = datetime.now(tz=UTC)
    store_path = tmp_path / "approvals.json"
    store = ApprovalWorkflowStore(store_path)

    def _sig(sid: str, exp_h: float, symbol: str = "BTCUSDT") -> StructuredTradeSignal:
        return StructuredTradeSignal(
            signal_id=sid,
            asset=symbol,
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
            signal_expiry=now + timedelta(hours=exp_h),
            confidence_assessment=ConfidenceAssessment(score=0.75, tier=ConfidenceTier.MODERATE),
            strategy_name="trend_following",
        )

    store.create_proposal(
        _sig("SIG-KEEP", 5.0),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.create_proposal(
        _sig("SIG-STALE", 0.5, symbol="ETHUSDT"),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )

    # Simulate restart 1 hour later
    restarted = ApprovalWorkflowStore(store_path)
    rec = restarted.recover_on_restart(now=now + timedelta(hours=1))
    assert any(p.signal_id == "SIG-KEEP" for p in rec.pending_signals)
    assert "SIG-STALE" in rec.expired_during_recovery
    stale_prop = restarted.get("SIG-STALE")
    assert stale_prop is not None
    assert stale_prop.state == ReviewLifecycleState.EXPIRED
    assert len(restarted.list_audit_log()) >= 3
