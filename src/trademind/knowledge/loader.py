"""Layer 1 KnowledgeRepository implementation for loading modules and rules."""

from __future__ import annotations

import os
from pathlib import Path

from trademind.core.exceptions import KnowledgeSkillError


def _discover_skill_root() -> Path:
    """Resolve knowledge/rules root across repo checkouts and wheel installs."""
    candidates: list[Path] = []
    env_root = os.environ.get("TRADEMIND_SKILL_ROOT")
    if env_root:
        candidates.append(Path(env_root))
    candidates.extend(
        [
            Path(__file__).resolve().parents[3],
            Path.cwd(),
            Path.home() / ".claude/skills/trademind-ai",
            Path.home() / ".agents/skills/trademind-ai",
            Path.home() / ".gemini/skills/trademind-ai",
        ]
    )
    for cand in candidates:
        if (cand / "knowledge").is_dir() and (cand / "rules").is_dir():
            return cand
    return Path(__file__).resolve().parents[3]


class FileSystemKnowledgeRepository:
    """Discovers and loads Layer 1 Markdown knowledge modules and rules."""

    def __init__(self, repo_root: Path | None = None) -> None:
        self._root = repo_root or _discover_skill_root()
        self._knowledge_dir = self._root / "knowledge"
        self._rules_dir = self._root / "rules"

    def list_modules(self) -> list[str]:
        if not self._knowledge_dir.is_dir():
            raise KnowledgeSkillError("Knowledge directory not found.")
        return sorted(p.stem for p in self._knowledge_dir.glob("*.md") if p.name != "README.md")

    def load_module(self, module_id: str) -> str:
        clean = module_id.removesuffix(".md")
        target = self._knowledge_dir / f"{clean}.md"
        if not target.is_file():
            raise KnowledgeSkillError(
                "Knowledge module not found.", context={"module_id": module_id}
            )
        return target.read_text(encoding="utf-8")

    def list_rules(self) -> list[str]:
        if not self._rules_dir.is_dir():
            raise KnowledgeSkillError("Rules directory not found.")
        return sorted(p.stem for p in self._rules_dir.glob("*.md") if p.name != "README.md")

    def load_rule(self, rule_name: str) -> str:
        clean = rule_name.removesuffix(".md")
        target = self._rules_dir / f"{clean}.md"
        if not target.is_file():
            raise KnowledgeSkillError("Rule file not found.", context={"rule_name": rule_name})
        return target.read_text(encoding="utf-8")
