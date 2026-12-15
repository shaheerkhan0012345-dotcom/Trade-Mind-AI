"""Regression tests for Phase 18.6: Unified Advanced Intelligence and Signal Integration."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from trademind.core.config import ExecutionSettings
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.analysis.multi_timeframe import TimeframeRole
from trademind.intelligence.signals.schemas import RiskPolicy
from trademind.intelligence.skill_interface import SkillEngineInterface
from trademind.intelligence.unified_signal import (
    ReproducibilityStore,
    UnifiedIntelligencePipeline,
)


def _make_bars(
    closes: list[float],
    *,
    symbol: str = "BTCUSDT",
    timeframe: Timeframe = Timeframe.H1,
    spread: float = 0.6,
    volumes: list[float] | None = None,
    end_time: datetime | None = None,
) -> list[OHLCVBar]:
    step = {
        Timeframe.M1: timedelta(minutes=1),
        Timeframe.M5: timedelta(minutes=5),
        Timeframe.M15: timedelta(minutes=15),
        Timeframe.M30: timedelta(minutes=30),
        Timeframe.H1: timedelta(hours=1),
        Timeframe.H4: timedelta(hours=4),
        Timeframe.D1: timedelta(days=1),
        Timeframe.W1: timedelta(weeks=1),
    }[timeframe]
    t_end = end_time or datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    t0 = t_end - step * len(closes)
    bars: list[OHLCVBar] = []
    for i, c in enumerate(closes):
        prev = closes[i - 1] if i > 0 else c - 0.1
        o = prev
        hi = max(o, c) + spread
        lo = min(o, c) - spread
        vol = volumes[i] if volumes is not None else 1500.0
        bars.append(
            OHLCVBar(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=t0 + step * i,
                open=round(o, 4),
                high=round(hi, 4),
                low=round(lo, 4),
                close=round(c, 4),
                volume=vol,
            )
        )
    return bars


def _uptrend_closes(n: int = 80, start: float = 100.0) -> list[float]:
    closes: list[float] = []
    price = start
    for i in range(n):
        # 5 up bars followed by 3 pullback bars creates clear HH/HL swings for sensitivity=2
        price += -0.65 if i % 8 in (5, 6, 7) else 0.90
        closes.append(round(price, 4))
    return closes


def _downtrend_closes(n: int = 80, start: float = 200.0) -> list[float]:
    closes: list[float] = []
    price = start
    for i in range(n):
        # 5 down bars followed by 3 bounce bars creates clear LH/LL swings for sensitivity=2
        price += 0.65 if i % 8 in (5, 6, 7) else -0.90
        closes.append(round(price, 4))
    return closes


def test_bullish_and_bearish_trends_across_asset_classes(tmp_path: Path) -> None:
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    store = ReproducibilityStore(tmp_path / "repro")
    pipeline = UnifiedIntelligencePipeline(reproducibility_store=store)

    # Crypto bullish BUY with reproducibility snapshot
    ltf_bull = _make_bars(
        _uptrend_closes(80), symbol="BTCUSDT", timeframe=Timeframe.H1, end_time=now
    )
    buy_rep = pipeline.run(
        "BTCUSDT",
        AssetClass.CRYPTO,
        Timeframe.H1,
        ltf_bull,
        provider="binance",
        as_of=now,
        persist_snapshot=True,
    )
    assert buy_rep.direction == "BUY"
    assert buy_rep.entry_zone is not None
    assert buy_rep.stop_loss is not None
    assert len(buy_rep.take_profit_levels) == 2
    assert buy_rep.risk_reward_estimate is not None and buy_rep.risk_reward_estimate >= 1.5
    assert buy_rep.confluence_score >= 0.45
    assert buy_rep.selected_strategy is not None
    assert buy_rep.explanation.evidence_supporting_buy

    # Reproducibility from persisted snapshot
    loaded = store.load(buy_rep.signal_id)
    reproduced = pipeline.reproduce_from_snapshot(loaded)
    assert reproduced.direction == buy_rep.direction
    assert reproduced.selected_strategy == buy_rep.selected_strategy
    assert reproduced.confluence_score == buy_rep.confluence_score

    # Forex bearish SELL (4h)
    fx_bear = _make_bars(
        _downtrend_closes(80), symbol="EURUSD", timeframe=Timeframe.H4, end_time=now
    )
    sell_rep = pipeline.run(
        "EURUSD",
        AssetClass.FOREX,
        Timeframe.H4,
        fx_bear,
        provider="finnhub",
        as_of=now,
    )
    assert sell_rep.direction == "SELL"
    assert sell_rep.stop_loss is not None and sell_rep.entry_zone is not None
    assert sell_rep.stop_loss > sell_rep.entry_zone[1]

    # Equity daily + Commodity daily + Index daily deterministic runs
    eq_bars = _make_bars(_uptrend_closes(80), symbol="AAPL", timeframe=Timeframe.D1, end_time=now)
    eq_rep = pipeline.run("AAPL", AssetClass.EQUITY, Timeframe.D1, eq_bars, as_of=now)
    assert eq_rep.direction == "BUY"

    cmd_bars = _make_bars(
        _uptrend_closes(80), symbol="XAUUSD", timeframe=Timeframe.D1, end_time=now
    )
    cmd_rep = pipeline.run("XAUUSD", AssetClass.COMMODITY, Timeframe.D1, cmd_bars, as_of=now)
    assert cmd_rep.direction == "BUY"

    idx_bars = _make_bars(
        _uptrend_closes(80),
        symbol="SPX",
        timeframe=Timeframe.D1,
        volumes=[0.0] * 80,
        end_time=now,
    )
    idx_rep = pipeline.run("SPX", AssetClass.INDEX, Timeframe.D1, idx_bars, as_of=now)
    assert "reliable_volume" in idx_rep.explanation.missing_evidence


def test_sideways_weak_confluence_and_false_breakout_no_trade() -> None:
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    pipeline = UnifiedIntelligencePipeline()

    # Sideways oscillation -> weak confluence -> NO_TRADE
    side_closes = [100.0 + (0.6 if i % 4 < 2 else -0.6) for i in range(80)]
    side_bars = _make_bars(side_closes, symbol="BTCUSDT", timeframe=Timeframe.H1, end_time=now)
    side_rep = pipeline.run(
        "BTCUSDT",
        AssetClass.CRYPTO,
        Timeframe.H1,
        side_bars,
        min_confluence_score=0.55,
        as_of=now,
    )
    assert side_rep.direction == "NO_TRADE"
    assert side_rep.entry_zone is None
    assert side_rep.stop_loss is None
    assert side_rep.take_profit_levels == []
    assert side_rep.explanation.no_trade_reasons

    # False breakout: spike above range then immediate reversal back inside
    fb_closes = [100.0 + (0.3 if i % 2 == 0 else -0.3) for i in range(77)] + [102.5, 100.2, 99.9]
    fb_bars = _make_bars(fb_closes, symbol="BTCUSDT", timeframe=Timeframe.H1, end_time=now)
    fb_rep = pipeline.run("BTCUSDT", AssetClass.CRYPTO, Timeframe.H1, fb_bars, as_of=now)
    assert fb_rep.direction == "NO_TRADE"


def test_conflicting_timeframes_and_liquidity_sweep_findings() -> None:
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    pipeline = UnifiedIntelligencePipeline()

    bull_1h = _make_bars(
        _uptrend_closes(85), symbol="BTCUSDT", timeframe=Timeframe.H1, end_time=now
    )
    bull_15m = _make_bars(
        _uptrend_closes(85), symbol="BTCUSDT", timeframe=Timeframe.M15, end_time=now
    )
    bear_4h = _make_bars(
        _downtrend_closes(85), symbol="BTCUSDT", timeframe=Timeframe.H4, end_time=now
    )

    conflict_rep = pipeline.run(
        "BTCUSDT",
        AssetClass.CRYPTO,
        Timeframe.H1,
        bull_1h,
        bars_by_role={
            TimeframeRole.HIGHER: (Timeframe.H4, bear_4h),
            TimeframeRole.MIDDLE: (Timeframe.H1, bull_1h),
            TimeframeRole.LOWER: (Timeframe.M15, bull_15m),
        },
        as_of=now,
    )
    assert conflict_rep.direction == "NO_TRADE"
    assert conflict_rep.conflicting_evidence
    assert any("conflict" in r.lower() for r in conflict_rep.explanation.no_trade_reasons)

    # Liquidity sweep fixture: clear swing high at -6 (105.4) swept by -1 (high=106.5, close=103.8)
    sweep_closes = [100.0 + (1.0 if i % 4 == 1 else -0.5) for i in range(72)]
    sweep_bars = _make_bars(sweep_closes, symbol="BTCUSDT", timeframe=Timeframe.H1, end_time=now)
    b_sw = sweep_bars[-6]
    sweep_bars[-6] = OHLCVBar(
        symbol=b_sw.symbol,
        timeframe=b_sw.timeframe,
        timestamp=b_sw.timestamp,
        open=103.0,
        high=105.4,
        low=102.5,
        close=103.5,
        volume=1800.0,
    )
    b_last = sweep_bars[-1]
    sweep_bars[-1] = OHLCVBar(
        symbol=b_last.symbol,
        timeframe=b_last.timeframe,
        timestamp=b_last.timestamp,
        open=104.0,
        high=106.5,
        low=103.5,
        close=103.8,
        volume=2500.0,
    )
    sweep_rep = pipeline.run("BTCUSDT", AssetClass.CRYPTO, Timeframe.H1, sweep_bars, as_of=now)
    assert any("sweep" in f.lower() for f in sweep_rep.liquidity_findings)


def test_stale_data_unsupported_market_expiry_and_rr_rejection() -> None:
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    pipeline = UnifiedIntelligencePipeline()

    # Stale data (ended 24 hours ago on 1h timeframe)
    stale_bars = _make_bars(
        _uptrend_closes(80),
        symbol="BTCUSDT",
        timeframe=Timeframe.H1,
        end_time=now - timedelta(hours=24),
    )
    stale_rep = pipeline.run("BTCUSDT", AssetClass.CRYPTO, Timeframe.H1, stale_bars, as_of=now)
    assert stale_rep.direction == "NO_TRADE"
    assert any("stale" in r.lower() for r in stale_rep.explanation.no_trade_reasons)

    # Unsupported timeframe for Forex (1m)
    fx_1m = _make_bars(_uptrend_closes(80), symbol="EURUSD", timeframe=Timeframe.M1, end_time=now)
    unsup_rep = pipeline.run("EURUSD", AssetClass.FOREX, Timeframe.M1, fx_1m, as_of=now)
    assert unsup_rep.direction == "NO_TRADE"
    assert any("not supported" in r.lower() for r in unsup_rep.explanation.no_trade_reasons)

    # Signal expiry (expiry_minutes <= 0)
    fresh_bars = _make_bars(
        _uptrend_closes(80), symbol="BTCUSDT", timeframe=Timeframe.H1, end_time=now
    )
    exp_rep = pipeline.run(
        "BTCUSDT", AssetClass.CRYPTO, Timeframe.H1, fresh_bars, expiry_minutes=0, as_of=now
    )
    assert exp_rep.direction == "NO_TRADE"
    assert any("expired" in r.lower() for r in exp_rep.explanation.no_trade_reasons)

    # Risk/reward rejection (policy min R:R = 5.0 > strategy R:R 2.0)
    rr_rep = pipeline.run(
        "BTCUSDT",
        AssetClass.CRYPTO,
        Timeframe.H1,
        fresh_bars,
        risk_policy=RiskPolicy(min_risk_reward_ratio=5.0),
        as_of=now,
    )
    assert rr_rep.direction == "NO_TRADE"


def test_conversational_skill_interface_and_execution_safety(tmp_path: Path) -> None:
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    skill = SkillEngineInterface(state_dir=tmp_path)

    btc_bars = _make_bars(
        _uptrend_closes(80), symbol="BTCUSDT", timeframe=Timeframe.H1, end_time=now
    )
    eth_bars = _make_bars(
        _downtrend_closes(80), symbol="ETHUSDT", timeframe=Timeframe.H1, end_time=now
    )

    res = skill.dispatch(
        "run_unified_analysis",
        symbol="BTCUSDT",
        market="crypto",
        timeframe="1h",
        bars=btc_bars,
        as_of=now,
    )
    assert res.success is True
    assert res.result["direction"] == "BUY"

    cmp_res = skill.dispatch(
        "compare_instruments",
        instruments=[
            {"symbol": "BTCUSDT", "market": "crypto", "timeframe": "1h", "bars": btc_bars},
            {"symbol": "ETHUSDT", "market": "crypto", "timeframe": "1h", "bars": eth_bars},
        ],
        as_of=now,
    )
    assert cmp_res.success is True
    assert cmp_res.result["count"] == 2

    # Safety verification: execution defaults remain paper + live disabled
    exec_cfg = ExecutionSettings()
    assert exec_cfg.mode == "paper"
    assert exec_cfg.live_trading_enabled is False
