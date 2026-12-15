"""Phase 23 unit, parity, and dependency-isolation tests for scripts/standalone_analyze.py."""

from __future__ import annotations

import ast
import csv
import json
import math
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts.standalone_analyze import (
    OHLCVRow,
    analyze_file,
    calc_adx,
    calc_atr,
    calc_bollinger,
    calc_ema,
    calc_macd,
    calc_rsi,
    calc_sma,
)

from trademind.core.models import OHLCVBar, Timeframe
from trademind.intelligence.indicators.momentum import macd as core_macd
from trademind.intelligence.indicators.momentum import rsi as core_rsi
from trademind.intelligence.indicators.moving_averages import (
    bollinger_bands as core_bb,
)
from trademind.intelligence.indicators.moving_averages import (
    ema as core_ema,
)
from trademind.intelligence.indicators.moving_averages import (
    sma as core_sma,
)
from trademind.intelligence.indicators.trend_volatility import adx as core_adx
from trademind.intelligence.indicators.trend_volatility import atr as core_atr

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "standalone_analyze.py"


def _make_trend_rows(count: int = 80, *, direction: str = "up") -> list[dict[str, object]]:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    rows: list[dict[str, object]] = []
    price = 100.0 if direction == "up" else 200.0
    for i in range(count):
        step = 0.8 if direction == "up" else -0.8
        # Symmetric small counter-wiggle so RSI/ADX/swings remain well-behaved
        wiggle = (0.25 if i % 4 == 0 else 0.0) * (1.0 if direction == "up" else -1.0)
        o = price
        c = max(10.0, price + step - wiggle)
        h = max(o, c) + 0.6
        low_p = min(o, c) - 0.5
        rows.append(
            {
                "timestamp": (start + timedelta(hours=i)).isoformat(),
                "open": round(o, 4),
                "high": round(h, 4),
                "low": round(low_p, 4),
                "close": round(c, 4),
                "volume": 1000.0 + i * 25.0,
            }
        )
        price = c
    return rows


def _write_csv(
    path: Path, rows: list[dict[str, object]], fieldnames: list[str] | None = None
) -> None:
    cols = fieldnames or list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=cols)
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.unit
def test_standalone_script_uses_stdlib_only_and_runs_isolated(tmp_path: Path) -> None:
    tree = ast.parse(SCRIPT_PATH.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for n in node.names:
                imported.add(n.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    assert imported <= set(sys.stdlib_module_names) | {"__future__"}

    csv_path = tmp_path / "btc.csv"
    _write_csv(csv_path, _make_trend_rows(80, direction="up"))
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            str(SCRIPT_PATH),
            str(csv_path),
            "--symbol",
            "BTCUSDT",
            "--market",
            "crypto",
            "--timeframe",
            "1h",
            "--equity",
            "10000",
            "--risk-pct",
            "1.0",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for key in (
        "market_information",
        "data_quality",
        "indicators",
        "market_structure",
        "strategy_results",
        "signal",
        "risk_analysis",
        "warnings",
        "analysis_limitations",
        "readable_report",
    ):
        assert key in out
    assert out["data_quality"]["valid"] is True
    assert out["signal"]["direction"] in {"BUY", "SELL", "NO_TRADE"}


@pytest.mark.unit
def test_indicator_numerical_parity_with_core_engine() -> None:
    raw = _make_trend_rows(80, direction="up")
    core_bars = [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=datetime.fromisoformat(str(r["timestamp"])),
            open=float(r["open"]),  # type: ignore[arg-type]
            high=float(r["high"]),  # type: ignore[arg-type]
            low=float(r["low"]),  # type: ignore[arg-type]
            close=float(r["close"]),  # type: ignore[arg-type]
            volume=float(r["volume"]),  # type: ignore[arg-type]
        )
        for r in raw
    ]
    std_bars = [
        OHLCVRow(
            timestamp=b.timestamp,
            open=b.open,
            high=b.high,
            low=b.low,
            close=b.close,
            volume=b.volume,
        )
        for b in core_bars
    ]
    closes = [b.close for b in core_bars]

    assert math.isclose(
        calc_sma(closes, 20)[-1] or 0.0, core_sma(closes, 20)[-1] or 0.0, rel_tol=1e-9
    )
    assert math.isclose(
        calc_ema(closes, 20)[-1] or 0.0, core_ema(closes, 20)[-1] or 0.0, rel_tol=1e-9
    )
    assert math.isclose(
        calc_rsi(closes, 14)[-1] or 0.0, core_rsi(closes, 14)[-1] or 0.0, rel_tol=1e-9
    )
    assert math.isclose(
        calc_macd(closes)["histogram"][-1] or 0.0,
        core_macd(closes)["histogram"][-1] or 0.0,
        rel_tol=1e-9,
    )
    assert math.isclose(
        calc_atr(std_bars, 14)[-1] or 0.0, core_atr(core_bars, 14)[-1] or 0.0, rel_tol=1e-9
    )
    assert math.isclose(
        calc_adx(std_bars, 14)["adx"][-1] or 0.0,
        core_adx(core_bars, 14)["adx"][-1] or 0.0,
        rel_tol=1e-9,
    )
    assert math.isclose(
        calc_bollinger(closes)["upper"][-1] or 0.0,
        core_bb(closes)["upper"][-1] or 0.0,
        rel_tol=1e-9,
    )


@pytest.mark.unit
def test_csv_aliases_and_json_formats(tmp_path: Path) -> None:
    rows = _make_trend_rows(60, direction="up")
    aliased = [
        {
            "time": r["timestamp"],
            "o": r["open"],
            "h": r["high"],
            "l": r["low"],
            "c": r["close"],
            "vol": r["volume"],
        }
        for r in rows
    ]
    csv_path = tmp_path / "aliased.csv"
    _write_csv(csv_path, aliased)
    res_csv = analyze_file(csv_path, symbol="ETHUSDT", asset_class="crypto", timeframe="1h")
    assert res_csv["data_quality"]["valid"] is True
    assert res_csv["data_quality"]["valid_bars"] == 60

    json_wrapped = tmp_path / "wrapped.json"
    json_wrapped.write_text(json.dumps({"candles": rows}), encoding="utf-8")
    res_json = analyze_file(json_wrapped, symbol="ETHUSDT", asset_class="crypto", timeframe="1h")
    assert res_json["data_quality"]["valid"] is True
    assert res_json["indicators"]["latest_close"] == res_csv["indicators"]["latest_close"]

    # Binance kline array format
    kline_rows = [
        [
            int(datetime.fromisoformat(str(r["timestamp"])).timestamp() * 1000),
            r["open"],
            r["high"],
            r["low"],
            r["close"],
            r["volume"],
        ]
        for r in rows
    ]
    kline_path = tmp_path / "klines.json"
    kline_path.write_text(json.dumps(kline_rows), encoding="utf-8")
    res_kline = analyze_file(kline_path, symbol="BTCUSDT", asset_class="crypto", timeframe="1h")
    assert res_kline["data_quality"]["valid"] is True
    assert res_kline["data_quality"]["valid_bars"] == 60


@pytest.mark.unit
def test_validation_rejects_corrupt_ohlc_negative_volume_duplicates_and_short_history(
    tmp_path: Path,
) -> None:
    # 1. Invalid OHLC (high < low)
    bad_rows = _make_trend_rows(35)
    bad_rows[5]["high"] = 1.0
    bad_rows[5]["low"] = 999.0
    bad_csv = tmp_path / "bad_ohlc.csv"
    _write_csv(bad_csv, bad_rows)
    res_bad = analyze_file(bad_csv)
    assert res_bad["data_quality"]["valid"] is False
    assert res_bad["signal"]["direction"] == "NO_TRADE"
    assert res_bad["indicators"] == {}

    # 2. Negative volume
    neg_rows = _make_trend_rows(35)
    neg_rows[2]["volume"] = -5.0
    neg_csv = tmp_path / "neg_vol.csv"
    _write_csv(neg_csv, neg_rows)
    res_neg = analyze_file(neg_csv)
    assert res_neg["data_quality"]["valid"] is False
    assert res_neg["signal"]["direction"] == "NO_TRADE"

    # 3. Duplicate timestamp
    dup_rows = _make_trend_rows(35)
    dup_rows[3]["timestamp"] = dup_rows[2]["timestamp"]
    dup_csv = tmp_path / "dup.csv"
    _write_csv(dup_csv, dup_rows)
    res_dup = analyze_file(dup_csv)
    assert res_dup["data_quality"]["valid"] is False
    assert res_dup["data_quality"]["duplicate_timestamps"] == 1

    # 4. Insufficient history (< 30 bars)
    short_csv = tmp_path / "short.csv"
    _write_csv(short_csv, _make_trend_rows(20))
    res_short = analyze_file(short_csv)
    assert res_short["data_quality"]["valid"] is False
    assert res_short["signal"]["direction"] == "NO_TRADE"
    assert any("Insufficient history" in e for e in res_short["data_quality"]["errors"])


@pytest.mark.unit
def test_signal_generation_and_market_risk_sizing_rules(tmp_path: Path) -> None:
    up_csv = tmp_path / "up.csv"
    _write_csv(up_csv, _make_trend_rows(80, direction="up"))
    res_crypto = analyze_file(
        up_csv,
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
        risk_pct=1.0,
    )
    assert len(res_crypto["strategy_results"]) == 6
    assert res_crypto["signal"]["direction"] == "BUY"
    assert res_crypto["signal"]["risk_reward_ratio"] >= 1.5
    assert res_crypto["risk_analysis"]["valid_stop_loss"] is True
    assert res_crypto["risk_analysis"]["risk_amount"] == 100.0
    assert res_crypto["risk_analysis"]["position_size_units"] > 0

    # Forex without contract/pip specs must NOT invent lot size
    res_fx = analyze_file(
        up_csv,
        symbol="EURUSD",
        asset_class="forex",
        timeframe="1h",
        account_equity=10000.0,
        risk_pct=1.0,
    )
    assert res_fx["risk_analysis"]["position_size_units"] is None
    assert any(
        "pip_value_per_lot" in w or "contract size" in w
        for w in res_fx["risk_analysis"]["warnings"]
    )

    # Downward trend generates SELL
    dn_csv = tmp_path / "down.csv"
    _write_csv(dn_csv, _make_trend_rows(80, direction="down"))
    res_dn = analyze_file(
        dn_csv,
        symbol="AAPL",
        asset_class="equity",
        timeframe="1d",
        account_equity=10000.0,
        risk_pct=1.0,
    )
    assert res_dn["signal"]["direction"] == "SELL"
    assert res_dn["signal"]["stop_loss"] > res_dn["signal"]["entry_price"]
