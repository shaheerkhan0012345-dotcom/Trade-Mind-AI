"""Phase 24 regression tests for Visual, Quantitative, and Combined trading analysis."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts.standalone_analyze import (
    analyze_combined,
    analyze_file,
    format_unified_report,
    select_analysis_mode,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "standalone_analyze.py"


def _make_ohlcv_rows(count: int = 80, *, direction: str = "up") -> list[dict[str, object]]:
    start = datetime(2026, 2, 1, tzinfo=UTC)
    rows: list[dict[str, object]] = []
    price = 100.0 if direction == "up" else 200.0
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


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.unit
def test_automatic_mode_selection_and_screenshot_preservation() -> None:
    assert select_analysis_mode(has_screenshot=True, has_ohlcv=False) == "visual_analysis"
    assert select_analysis_mode(has_screenshot=False, has_ohlcv=True) == "quantitative_analysis"
    assert select_analysis_mode(has_screenshot=True, has_ohlcv=True) == "combined_analysis"
    assert select_analysis_mode(has_screenshot=False, has_ohlcv=False) == "insufficient_inputs"

    skill_text = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert "Visual Analysis Mode" in skill_text
    assert "Quantitative Analysis Mode" in skill_text
    assert "Combined Analysis Mode" in skill_text
    assert "[visually_estimated]" in skill_text
    assert "[quantitatively_calculated]" in skill_text
    assert "[user_provided]" in skill_text


@pytest.mark.unit
def test_csv_and_json_quantitative_modes_and_unified_report(tmp_path: Path) -> None:
    rows = _make_ohlcv_rows(80, direction="up")
    csv_path = tmp_path / "btc.csv"
    json_path = tmp_path / "btc.json"
    _write_csv(csv_path, rows)
    json_path.write_text(json.dumps({"candles": rows}), encoding="utf-8")

    res_csv = analyze_file(
        csv_path,
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    res_json = analyze_file(
        json_path,
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    assert res_csv["signal"]["direction"] == "BUY"
    assert res_json["signal"]["direction"] == "BUY"

    report = format_unified_report(res_csv)
    for section in (
        "1. **Market and timeframe**",
        "2. **Analysis mode**",
        "3. **Data quality**",
        "4. **Market direction**",
        "5. **Market structure**",
        "6. **Indicator analysis**",
        "7. **Strategy evaluation**",
        "8. **Entry**",
        "9. **Stop loss**",
        "10. **Targets**",
        "11. **Risk/reward**",
        "12. **Confidence and uncertainty**",
        "13. **Reasons supporting the decision**",
        "14. **Reasons against the decision**",
        "15. **Final result**",
    ):
        assert section in report
    assert "[user_provided]" in report
    assert "[quantitatively_calculated]" in report


@pytest.mark.unit
def test_combined_analysis_aligned_and_conflicting(tmp_path: Path) -> None:
    csv_path = tmp_path / "btc_up.csv"
    _write_csv(csv_path, _make_ohlcv_rows(80, direction="up"))

    aligned_visual = {
        "symbol": "BTCUSDT",
        "timeframe": "1h",
        "trend_direction": "bullish",
        "market_structure": "bullish",
        "momentum": "bullish",
        "direction": "BUY",
    }
    res_aligned = analyze_combined(
        csv_path,
        aligned_visual,
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    assert res_aligned["analysis_mode"] == "combined_analysis"
    assert res_aligned["combined_comparison"]["directional_conflict"] is False
    assert res_aligned["signal"]["direction"] == "BUY"
    assert "[visually_estimated]" in res_aligned["readable_report"]

    # Conflicting visual observation (bearish SELL vs quantitative bullish BUY)
    conflicting_visual = {
        "symbol": "BTCUSDT",
        "timeframe": "1h",
        "trend_direction": "bearish",
        "market_structure": "bearish",
        "momentum": "bearish",
        "direction": "SELL",
    }
    res_conflict = analyze_combined(
        csv_path,
        conflicting_visual,
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    assert res_conflict["combined_comparison"]["directional_conflict"] is True
    assert len(res_conflict["combined_comparison"]["disagreements"]) >= 3
    assert res_conflict["signal"]["direction"] == "NO_TRADE"
    assert "conflict" in res_conflict["signal"]["explanation"].lower()


@pytest.mark.unit
def test_combined_cli_with_missing_or_unreadable_info(tmp_path: Path) -> None:
    short_csv = tmp_path / "short.csv"
    _write_csv(short_csv, _make_ohlcv_rows(15, direction="up"))
    visual_json = tmp_path / "visual.json"
    visual_json.write_text(
        json.dumps({"direction": "BUY", "unreadable_labels": True}),
        encoding="utf-8",
    )

    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            str(SCRIPT_PATH),
            str(short_csv),
            "--symbol",
            "BTCUSDT",
            "--market",
            "crypto",
            "--timeframe",
            "1h",
            "--visual-json",
            str(visual_json),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["signal"]["direction"] == "NO_TRADE"
    assert out["data_quality"]["valid"] is False
    assert any("unreadable" in d for d in out["combined_comparison"]["disagreements"])
