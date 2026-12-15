"""Phase 26 tests for complete standalone Claude Skill packaging and ZIP execution."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts.install_skill import package_skill_zip, validate_skill_package
from scripts.secret_scan import scan_zip_archive

REPO_ROOT = Path(__file__).resolve().parents[2]


def _write_sample_csv(path: Path, count: int = 80) -> None:
    start = datetime(2026, 3, 1, tzinfo=UTC)
    price = 100.0
    rows: list[dict[str, object]] = []
    for i in range(count):
        wiggle = 0.25 if i % 4 == 0 else 0.0
        o = price
        c = price + 0.8 - wiggle
        h = max(o, c) + 0.6
        low_p = min(o, c) - 0.5
        rows.append(
            {
                "timestamp": (start + timedelta(hours=i)).isoformat(),
                "open": round(o, 4),
                "high": round(h, 4),
                "low": round(low_p, 4),
                "close": round(c, 4),
                "volume": 1000.0 + i * 20.0,
            }
        )
        price = c
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.unit
def test_packaged_skill_zip_includes_standalone_script_and_executes_isolated(
    tmp_path: Path,
) -> None:
    zip_path = tmp_path / "trademind-ai-skill.zip"
    package_skill_zip(REPO_ROOT, zip_path)

    assert validate_skill_package(zip_path) == []
    assert scan_zip_archive(zip_path) == []

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        assert "trademind-ai/SKILL.md" in names
        assert "trademind-ai/scripts/standalone_analyze.py" in names
        assert "trademind-ai/references/DUAL_MODE_ANALYSIS.md" in names
        assert "trademind-ai/references/INSTALLATION.md" in names
        assert "trademind-ai/rules/signal_generation_rules.md" in names
        assert "trademind-ai/knowledge/01_financial_market_fundamentals.md" in names
        assert not any(Path(n).name == ".env" or Path(n).name.startswith(".env.") for n in names)
        assert not any("__pycache__" in n or n.endswith(".pyc") for n in names)
        assert not any(n.startswith("trademind-ai/src/") for n in names)

        extract_dir = tmp_path / "extracted"
        zf.extractall(extract_dir)

    sample_csv = tmp_path / "sample.csv"
    _write_sample_csv(sample_csv, count=80)
    bundled_script = extract_dir / "trademind-ai" / "scripts" / "standalone_analyze.py"
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            str(bundled_script),
            str(sample_csv),
            "--symbol",
            "BTCUSDT",
            "--market",
            "crypto",
            "--timeframe",
            "1h",
            "--equity",
            "10000",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["data_quality"]["valid"] is True
    assert out["signal"]["direction"] == "BUY"
    assert out["risk_analysis"]["position_size_units"] > 0
