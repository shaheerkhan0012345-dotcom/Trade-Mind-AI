"""Phase 15.2 tests for Claude-compatible TradeMind AI skill packaging."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from scripts.install_skill import (
    SKILL_NAME,
    _parse_frontmatter,
    install_skill,
    main,
    package_skill_zip,
    validate_skill_package,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.unit
def test_skill_md_frontmatter_meets_claude_constraints() -> None:
    skill_md = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
    fm = _parse_frontmatter(skill_md)

    name = fm.get("name", "")
    description = fm.get("description", "")
    compatibility = fm.get("compatibility", "")

    assert name == SKILL_NAME
    assert 1 <= len(name) <= 64
    assert "claude" not in name.lower()
    assert "anthropic" not in name.lower()
    assert 1 <= len(description) <= 1024
    assert 1 <= len(compatibility) <= 500


@pytest.mark.unit
def test_package_skill_zip_structure_and_validation(tmp_path: Path) -> None:
    zip_path = tmp_path / "trademind-ai-skill.zip"
    package_skill_zip(REPO_ROOT, zip_path)

    assert zip_path.is_file()
    errors = validate_skill_package(zip_path)
    assert errors == []

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())

    assert "trademind-ai/SKILL.md" in names
    assert "trademind-ai/references/INSTALLATION.md" in names
    assert "trademind-ai/references/SKILL_INTEGRATION_GUIDE.md" in names
    assert "trademind-ai/references/SKILL_ARCHITECTURE_AND_INVOCATION.md" in names
    assert "trademind-ai/assets/.env.example" not in names
    assert not any(Path(n).name == ".env" or Path(n).name.startswith(".env.") for n in names)

    knowledge_files = [
        n for n in names if n.startswith("trademind-ai/knowledge/") and n.endswith(".md")
    ]
    assert len(knowledge_files) >= 25
    assert any(n.startswith("trademind-ai/rules/") and n.endswith(".md") for n in names)

    extract_dir = tmp_path / "extracted"
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(extract_dir)
    assert (extract_dir / "trademind-ai" / "SKILL.md").is_file()


@pytest.mark.unit
def test_package_and_install_exclude_secrets_and_caches(tmp_path: Path) -> None:
    fake_repo = tmp_path / "repo"
    (fake_repo / "knowledge" / "__pycache__").mkdir(parents=True)
    (fake_repo / "rules").mkdir(parents=True)
    (fake_repo / "docs").mkdir(parents=True)

    (fake_repo / "SKILL.md").write_text(
        "---\nname: trademind-ai\ndescription: Test skill\n---\nBody\n",
        encoding="utf-8",
    )
    (fake_repo / ".env").write_text("SECRET=should_not_leak\n", encoding="utf-8")
    (fake_repo / ".env.example").write_text("TRADEMIND_EXECUTION__MODE=paper\n", encoding="utf-8")
    (fake_repo / "knowledge" / "01.md").write_text("# Module 1\n", encoding="utf-8")
    (fake_repo / "knowledge" / ".env.local").write_text("TOKEN=secret\n", encoding="utf-8")
    (fake_repo / "knowledge" / "__pycache__" / "mod.cpython-311.pyc").write_bytes(b"pyc")
    (fake_repo / "rules" / "safety.md").write_text("# Safety\n", encoding="utf-8")
    (fake_repo / "docs" / "INSTALLATION.md").write_text("# Install\n", encoding="utf-8")

    zip_path = tmp_path / "out.zip"
    package_skill_zip(fake_repo, zip_path)
    assert validate_skill_package(zip_path) == []

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
    assert "trademind-ai/knowledge/01.md" in names
    assert "trademind-ai/assets/.env.example" not in names
    assert all("__pycache__" not in n and not n.endswith(".pyc") for n in names)
    assert all(Path(n).name != ".env" and not Path(n).name.startswith(".env.") for n in names)
    assert (fake_repo / ".env.example").is_file()

    install_dir = tmp_path / "installed"
    install_skill(fake_repo, install_dir)
    assert (install_dir / "SKILL.md").is_file()
    assert (install_dir / "knowledge" / "01.md").is_file()
    assert not (install_dir / "knowledge" / "__pycache__").exists()
    assert not (install_dir / "knowledge" / ".env.local").exists()


@pytest.mark.unit
def test_validate_skill_package_rejects_invalid_archives(tmp_path: Path) -> None:
    no_wrapper = tmp_path / "no_wrapper.zip"
    with zipfile.ZipFile(no_wrapper, "w") as zf:
        zf.writestr("SKILL.md", "---\nname: trademind-ai\ndescription: x\n---\n")
    errors = validate_skill_package(no_wrapper)
    assert any("wrapper" in e for e in errors)

    secret_zip = tmp_path / "secret.zip"
    with zipfile.ZipFile(secret_zip, "w") as zf:
        zf.writestr("trademind-ai/SKILL.md", "---\nname: claude-trader\ndescription: x\n---\n")
        zf.writestr("trademind-ai/.env", "API_KEY=123\n")
    errors = validate_skill_package(secret_zip)
    assert any("claude" in e.lower() for e in errors)
    assert any("Excluded or sensitive" in e for e in errors)


@pytest.mark.unit
def test_cli_package_and_validate_zip(tmp_path: Path) -> None:
    zip_path = tmp_path / "cli_skill.zip"
    assert main(["--package-zip", str(zip_path)]) == 0
    assert main(["--validate-zip", str(zip_path)]) == 0
