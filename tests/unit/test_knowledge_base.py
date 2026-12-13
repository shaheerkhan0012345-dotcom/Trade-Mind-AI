"""Unit tests validating the 25-module Layer 1 knowledge base."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

EXPECTED_MODULE_PREFIXES = [f"{i:02d}_" for i in range(1, 26)]

REQUIRED_SECTIONS = [
    "## 1. Introduction",
    "## 2. Complete Concept Explanation",
    "## 3. How the Concept Works",
    "## 4. Mathematical Formulas",
    "## 5. Realistic Examples",
    "## 6. Practical Applications",
    "## 7. Entry and Exit Considerations",
    "## 8. Advantages",
    "## 9. Disadvantages",
    "## 10. Common Mistakes",
    "## 11. Limitations",
    "## 12. When Not to Use It",
    "## 13. How AI Should Interpret It",
    "## 14. Related Concepts",
    "## 15. Research Sources",
]


@pytest.mark.unit
def test_all_25_knowledge_modules_exist(repo_root: Path) -> None:
    knowledge_dir = repo_root / "knowledge"
    md_files = sorted(p.name for p in knowledge_dir.glob("*.md") if p.name != "README.md")
    assert len(md_files) == 25, f"Expected 25 knowledge modules, found {len(md_files)}: {md_files}"

    for prefix, filename in zip(EXPECTED_MODULE_PREFIXES, md_files, strict=True):
        assert filename.startswith(prefix), (
            f"Expected module starting with {prefix}, got {filename}"
        )


@pytest.mark.unit
def test_knowledge_modules_contain_all_15_sections_and_sources(repo_root: Path) -> None:
    knowledge_dir = repo_root / "knowledge"
    md_files = sorted(p for p in knowledge_dir.glob("*.md") if p.name != "README.md")

    for module_path in md_files:
        text = module_path.read_text(encoding="utf-8")
        for section in REQUIRED_SECTIONS:
            assert section in text, f"{module_path.name} missing required section: {section}"
        assert "https://" in text, f"{module_path.name} must include verified https:// source URLs"


@pytest.mark.unit
def test_knowledge_internal_cross_references_resolve(repo_root: Path) -> None:
    knowledge_dir = repo_root / "knowledge"
    md_files = sorted(knowledge_dir.glob("*.md"))
    link_pattern = re.compile(r"\[[^\]]+\]\(([^)]+\.md)\)")

    for md_path in md_files:
        text = md_path.read_text(encoding="utf-8")
        for target in link_pattern.findall(text):
            resolved = (md_path.parent / target).resolve()
            assert resolved.is_file(), f"Broken link in {md_path.name}: {target}"
