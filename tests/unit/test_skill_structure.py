"""Unit tests validating Agent Skills specification compliance and repo structure."""

from __future__ import annotations

import re
from pathlib import Path

import pytest


@pytest.mark.unit
def test_skill_md_frontmatter_meets_agentskills_spec(repo_root: Path) -> None:
    skill_file = repo_root / "SKILL.md"
    assert skill_file.is_file(), "Root SKILL.md must exist"

    content = skill_file.read_text(encoding="utf-8")
    assert content.startswith("---\n"), "SKILL.md must begin with YAML frontmatter"

    parts = content.split("---\n", 2)
    assert len(parts) >= 3, "SKILL.md frontmatter must be closed with ---"
    frontmatter = parts[1]

    name_match = re.search(r"^name:\s*(.+)$", frontmatter, re.MULTILINE)
    assert name_match is not None, "SKILL.md frontmatter must include 'name'"
    skill_name = name_match.group(1).strip()
    assert 1 <= len(skill_name) <= 64
    assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", skill_name), (
        "Skill name must use lowercase alphanumeric and single hyphens only"
    )

    assert "description:" in frontmatter, "SKILL.md frontmatter must include 'description'"


@pytest.mark.unit
def test_three_layer_directories_exist(repo_root: Path) -> None:
    expected_dirs = [
        "knowledge",
        "rules",
        "docs",
        "scripts",
        "src/trademind/core",
        "src/trademind/knowledge",
        "src/trademind/intelligence/market_data",
        "src/trademind/intelligence/news",
        "src/trademind/intelligence/calendar",
        "src/trademind/intelligence/indicators",
        "src/trademind/intelligence/analysis",
        "src/trademind/intelligence/strategy",
        "src/trademind/intelligence/signals",
        "src/trademind/execution/paper",
        "src/trademind/execution/monitoring",
        "src/trademind/execution/brokers",
        "src/trademind/execution/live",
        "tests/unit",
        "tests/integration",
    ]
    for rel_path in expected_dirs:
        assert (repo_root / rel_path).is_dir(), f"Missing directory: {rel_path}"
