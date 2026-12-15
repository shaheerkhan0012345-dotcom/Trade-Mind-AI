"""Phase 27 QA security, network-isolation, and packaging hygiene tests."""

from __future__ import annotations

import ast
import zipfile
from pathlib import Path

import pytest
from scripts.install_skill import package_skill_zip, validate_skill_package
from scripts.secret_scan import scan_directory, scan_zip_archive
from scripts.standalone_analyze import analyze_file

REPO_ROOT = Path(__file__).resolve().parents[2]
STANDALONE_SCRIPT = REPO_ROOT / "scripts" / "standalone_analyze.py"


@pytest.mark.unit
def test_standalone_analyzer_makes_no_network_imports() -> None:
    tree = ast.parse(STANDALONE_SCRIPT.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for n in node.names:
                imported.add(n.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    forbidden_network = {
        "socket",
        "urllib",
        "http",
        "httpx",
        "requests",
        "ssl",
        "ftplib",
        "smtplib",
    }
    assert imported.isdisjoint(forbidden_network)


@pytest.mark.unit
def test_standalone_analyzer_handles_empty_or_corrupt_files_safely(tmp_path: Path) -> None:
    empty_file = tmp_path / "empty.csv"
    empty_file.write_text("", encoding="utf-8")
    res_empty = analyze_file(empty_file, symbol="BTCUSDT", asset_class="crypto", timeframe="1h")
    assert res_empty["data_quality"]["valid"] is False
    assert res_empty["signal"]["direction"] == "NO_TRADE"

    bad_json = tmp_path / "corrupt.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    res_bad = analyze_file(bad_json, symbol="BTCUSDT", asset_class="crypto", timeframe="1h")
    assert res_bad["data_quality"]["valid"] is False
    assert res_bad["signal"]["direction"] == "NO_TRADE"


@pytest.mark.unit
def test_final_skill_zip_hygiene_and_repo_secret_scan(tmp_path: Path) -> None:
    zip_path = tmp_path / "trademind-ai-skill.zip"
    package_skill_zip(REPO_ROOT, zip_path)
    assert validate_skill_package(zip_path) == []
    assert scan_zip_archive(zip_path) == []
    assert scan_directory(REPO_ROOT, include_env_files=False) == []

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()

    forbidden_suffixes = (".db", ".sqlite", ".sqlite3", ".log", ".pyc", ".pyo", ".pyd")
    assert not any(n.lower().endswith(forbidden_suffixes) for n in names)
    assert not any(Path(n).name == ".env" or Path(n).name.startswith(".env.") for n in names)
    assert not any(".venv" in n or "__pycache__" in n or "/src/" in n for n in names)
