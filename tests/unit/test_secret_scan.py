"""Unit tests for automated secret scanning (Phase 21 release audit)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from scripts.secret_scan import scan_directory, scan_text_content, scan_zip_archive

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.unit
def test_secret_scanner_detects_tokens_keys_passwords_and_never_echoes_values(
    tmp_path: Path,
) -> None:
    secret_token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
    priv_header = "-----BEGIN RSA " + "PRIVATE KEY-----"
    findings_tok = scan_text_content("cfg.py", f'TOKEN = "{secret_token}"\n')
    findings_key = scan_text_content("id.txt", f"{priv_header}\nabc\n")
    findings_url = scan_text_content("url.py", 'DSN = "https://user:supersecret@api.example.com"\n')
    findings_pwd = scan_text_content(".env.prod", "BROKER_API_KEY=real_prod_key_987654321\n")

    assert any(f.category == "API_KEY_OR_TOKEN" for f in findings_tok)
    assert any(f.category == "PRIVATE_KEY" for f in findings_key)
    assert any(f.category == "EMBEDDED_CREDENTIAL" for f in findings_url)
    assert any(f.category == "PASSWORD_OR_SECRET" for f in findings_pwd)

    # Ensure no finding object contains the raw secret value
    for f in findings_tok + findings_key + findings_url + findings_pwd:
        assert secret_token not in f.remediation
        assert "supersecret" not in f.remediation
        assert "real_prod_key_987654321" not in f.remediation


@pytest.mark.unit
def test_secret_scanner_flags_env_example_inside_zip_but_allows_in_repo(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".env.example").write_text(
        "TRADEMIND_EXECUTION__MODE=paper\n"
        "TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false\n"
        "ALPACA_API_KEY=your_alpaca_key_here\n",
        encoding="utf-8",
    )
    assert scan_directory(repo) == []

    zip_path = tmp_path / "bad-skill.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("trademind-ai/assets/.env.example", "TRADEMIND_EXECUTION__MODE=paper\n")
    zip_findings = scan_zip_archive(zip_path)
    assert any(
        f.category == "SENSITIVE_FILENAME" and f.file_path.endswith(".env.example")
        for f in zip_findings
    )


@pytest.mark.unit
def test_repository_passes_automated_secret_scan() -> None:
    findings = scan_directory(REPO_ROOT, include_env_files=False)
    assert findings == []
