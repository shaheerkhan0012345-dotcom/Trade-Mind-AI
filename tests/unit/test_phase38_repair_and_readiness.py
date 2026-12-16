"""Phase 38 regression tests: extreme values, file errors, open_time_ms, gaps, R:R, NO_TRADE."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts.standalone_analyze import analyze_file, generate_signal_and_risk

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "standalone_analyze.py"


def _make_bars(count: int = 80, *, direction: str = "up") -> list[dict[str, object]]:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    price = 100.0 if direction == "up" else 200.0
    rows: list[dict[str, object]] = []
    for i in range(count):
        step = 0.8 if direction == "up" else -0.8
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
                "volume": 1200.0 + i * 20.0,
            }
        )
        price = c
    return rows


def _write_csv(path: Path, rows: list[dict[str, object]], delimiter: str = ",") -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()), delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.unit
def test_extreme_value_outliers_and_negative_tp_protection(tmp_path: Path) -> None:
    # 1. Extreme magnitude > MAX_SAFE_PRICE
    rows_big = _make_bars(40)
    rows_big[10]["high"] = 1e18
    p_big = tmp_path / "big.csv"
    _write_csv(p_big, rows_big)
    res_big = analyze_file(p_big)
    assert res_big["data_quality"]["valid"] is False
    assert res_big["signal"]["direction"] == "NO_TRADE"
    assert res_big["signal"]["entry_price"] is None

    # 2. Extreme spike outlier on normal 100.0 dataset
    rows_spike = _make_bars(60, direction="down")
    rows_spike[50]["high"] = 8000.0
    p_spike = tmp_path / "spike.csv"
    _write_csv(p_spike, rows_spike)
    res_spike = analyze_file(p_spike)
    assert res_spike["data_quality"]["valid"] is False
    assert res_spike["signal"]["direction"] == "NO_TRADE"
    assert res_spike["signal"]["take_profit_1"] is None

    # 3. Direct non-physical negative SELL TP guard in generate_signal_and_risk
    sig, risk = generate_signal_and_risk(
        ind={"latest_close": 10.0, "atr_14": 5.0, "market_regime": "trending_bearish"},
        struct={"trend_structure": "bearish"},
        strategies=[
            {
                "strategy_name": "trend_following",
                "eligible": True,
                "direction": "SELL",
                "score": 1.0,
                "conditions_satisfied": ["ok"],
            }
        ],
        asset_class="crypto",
        account_equity=10000.0,
        risk_pct=1.0,
    )
    assert sig["direction"] == "NO_TRADE"
    assert sig["take_profit_1"] is None
    assert risk["valid_stop_loss"] is False


@pytest.mark.unit
def test_file_errors_missing_binary_encoding_delimiter_and_malformed(tmp_path: Path) -> None:
    # 1. Missing file (both analyze_file and CLI without traceback)
    missing = tmp_path / "does_not_exist.csv"
    res_missing = analyze_file(missing)
    assert res_missing["data_quality"]["valid"] is False
    assert res_missing["signal"]["direction"] == "NO_TRADE"
    assert res_missing["signal"]["entry_price"] is None

    proc = subprocess.run(
        [sys.executable, "-I", str(SCRIPT_PATH), str(missing)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode in {0, 1}
    if "Traceback" in proc.stderr:
        trademind_frames = (
            "standalone_analyze.py",
            "analyze_file",
            "analyze_combined",
            "_load_raw_records",
            "load_and_validate_ohlcv",
            "trademind",
        )
        assert not any(frame in proc.stderr for frame in trademind_frames), proc.stderr
    cli_out = json.loads(proc.stdout)
    assert cli_out["data_quality"]["valid"] is False
    assert len(cli_out["data_quality"]["errors"]) >= 1
    assert cli_out["signal"]["direction"] == "NO_TRADE"
    assert cli_out["signal"]["entry_price"] is None
    assert cli_out["signal"]["stop_loss"] is None
    assert cli_out["signal"]["take_profit_1"] is None

    # 2. Empty file
    empty = tmp_path / "empty.csv"
    empty.write_text("", encoding="utf-8")
    assert analyze_file(empty)["signal"]["direction"] == "NO_TRADE"

    # 3. Binary garbage
    bin_file = tmp_path / "garbage.csv"
    bin_file.write_bytes(b"\x00\x01\xff\xfe\x89PNG\r\n\x1a\n")
    res_bin = analyze_file(bin_file)
    assert res_bin["data_quality"]["valid"] is False
    assert res_bin["signal"]["direction"] == "NO_TRADE"

    # 4. Invalid UTF-8 encoding
    enc_file = tmp_path / "bad_utf8.csv"
    enc_file.write_bytes(b"timestamp,open,high,low,close,volume\n\x80\x81\x82")
    res_enc = analyze_file(enc_file)
    assert res_enc["data_quality"]["valid"] is False
    assert res_enc["signal"]["direction"] == "NO_TRADE"

    # 5. Wrong delimiter (semicolon)
    semi = tmp_path / "semicolon.csv"
    _write_csv(semi, _make_bars(40), delimiter=";")
    res_semi = analyze_file(semi)
    assert res_semi["data_quality"]["valid"] is False
    assert any("delimiter" in e for e in res_semi["data_quality"]["errors"])

    # 6. Malformed JSON
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{broken", encoding="utf-8")
    assert analyze_file(bad_json)["signal"]["direction"] == "NO_TRADE"


@pytest.mark.unit
def test_cryptofetch_open_time_ms_close_time_ms_and_unix_timestamps(tmp_path: Path) -> None:
    base_rows = _make_bars(81, direction="up")
    cf_rows = []
    for idx, r in enumerate(base_rows):
        dt = datetime.fromisoformat(str(r["timestamp"]))
        open_ms = int(dt.timestamp() * 1000)
        # Last bar has only 10 minutes elapsed in a 1h candle -> incomplete!
        close_ms = open_ms + (600_000 if idx == len(base_rows) - 1 else 3_599_999)
        cf_rows.append(
            {
                "open_time_ms": open_ms,
                "close_time_ms": close_ms,
                "open": r["open"],
                "high": r["high"],
                "low": r["low"],
                "close": r["close"],
                "volume": r["volume"],
            }
        )
    cf_csv = tmp_path / "cryptofetch_1h.csv"
    _write_csv(cf_csv, cf_rows)
    original = cf_csv.read_bytes()

    res = analyze_file(cf_csv, symbol="BTCUSDT", asset_class="crypto", timeframe="1h")
    assert cf_csv.read_bytes() == original
    assert res["data_quality"]["valid"] is True
    assert res["data_quality"]["excluded_incomplete_count"] == 1
    assert res["data_quality"]["valid_bars"] == 80
    assert res["signal"]["direction"] == "BUY"

    # Unix seconds format
    sec_rows = [
        {
            "timestamp": int(datetime.fromisoformat(str(r["timestamp"])).timestamp()),
            "open": r["open"],
            "high": r["high"],
            "low": r["low"],
            "close": r["close"],
            "volume": r["volume"],
        }
        for r in base_rows
    ]
    sec_csv = tmp_path / "unix_sec.csv"
    _write_csv(sec_csv, sec_rows)
    assert analyze_file(sec_csv, timeframe="1h")["data_quality"]["valid"] is True


@pytest.mark.unit
def test_gap_severity_and_configurable_rr_no_trade(tmp_path: Path) -> None:
    # 1. Minor gap (1 missing bar out of 79) -> warning, still valid
    rows = _make_bars(80, direction="up")
    rows_minor = [*rows[:20], *rows[21:]]
    p_minor = tmp_path / "minor_gap.csv"
    _write_csv(p_minor, rows_minor)
    res_minor = analyze_file(p_minor, symbol="BTCUSDT", asset_class="crypto", timeframe="1h")
    assert res_minor["data_quality"]["valid"] is True
    assert res_minor["data_quality"]["gap_severity"] == "minor"

    # 2. Substantial gap (15h missing jump) -> rejected NO_TRADE
    rows_sub = [*rows[:20], *rows[35:]]
    p_sub = tmp_path / "sub_gap.csv"
    _write_csv(p_sub, rows_sub)
    res_sub = analyze_file(p_sub, symbol="BTCUSDT", asset_class="crypto", timeframe="1h")
    assert res_sub["data_quality"]["valid"] is False
    assert res_sub["data_quality"]["gap_severity"] == "substantial"
    assert res_sub["signal"]["direction"] == "NO_TRADE"
    assert res_sub["signal"]["entry_price"] is None

    # 3. Higher min_risk_reward rejects 1.5R default TP1 cleanly with NO_TRADE
    p_full = tmp_path / "full.csv"
    _write_csv(p_full, rows)
    res_rr = analyze_file(
        p_full, symbol="BTCUSDT", asset_class="crypto", timeframe="1h", min_risk_reward=2.0
    )
    assert res_rr["signal"]["direction"] == "NO_TRADE"
    assert res_rr["signal"]["entry_price"] is None
    assert res_rr["signal"]["stop_loss"] is None
    assert res_rr["signal"]["take_profit_1"] is None
