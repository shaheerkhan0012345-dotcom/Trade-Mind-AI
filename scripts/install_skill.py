"""Install TradeMind AI skill files into supported AI agent platforms."""

from __future__ import annotations

import argparse
import re
import shutil
import zipfile
from pathlib import Path

SKILL_NAME = "trademind-ai"
SKILL_ITEMS = ("SKILL.md", "knowledge", "rules")
PORTABLE_EXTRA_FILES: tuple[tuple[str, str], ...] = (
    ("docs/INSTALLATION.md", "references/INSTALLATION.md"),
    ("docs/SKILL_INTEGRATION_GUIDE.md", "references/SKILL_INTEGRATION_GUIDE.md"),
    (
        "docs/SKILL_ARCHITECTURE_AND_INVOCATION.md",
        "references/SKILL_ARCHITECTURE_AND_INVOCATION.md",
    ),
    ("docs/CONVERSATIONAL_SIGNALS.md", "references/CONVERSATIONAL_SIGNALS.md"),
    ("docs/DUAL_MODE_ANALYSIS.md", "references/DUAL_MODE_ANALYSIS.md"),
    ("docs/RESEARCH_AND_BACKTESTING.md", "references/RESEARCH_AND_BACKTESTING.md"),
    ("docs/SANDBOX_INTEGRATION_GUIDE.md", "references/SANDBOX_INTEGRATION_GUIDE.md"),
    ("docs/RECOVERY_AND_BACKUPS.md", "references/RECOVERY_AND_BACKUPS.md"),
    ("scripts/standalone_analyze.py", "scripts/standalone_analyze.py"),
)
_EXCLUDED_NAMES = frozenset(
    {
        "__pycache__",
        ".venv",
        ".git",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".DS_Store",
        "Thumbs.db",
        ".env",
    }
)
_EXCLUDED_SUFFIXES = (".pyc", ".pyo", ".pyd", ".tmp", ".bak", ".swp")
_NAME_PATTERN = re.compile(r"^[a-z0-9-]+$")

PLATFORM_PATHS: dict[str, dict[str, Path]] = {
    "claude": {
        "project": Path(".claude/skills") / SKILL_NAME,
        "global": Path.home() / ".claude/skills" / SKILL_NAME,
    },
    "codex": {
        "project": Path(".agents/skills") / SKILL_NAME,
        "global": Path.home() / ".agents/skills" / SKILL_NAME,
    },
    "antigravity": {
        "project": Path(".gemini/skills") / SKILL_NAME,
        "global": Path.home() / ".gemini/skills" / SKILL_NAME,
    },
    "gemini-cli": {
        "project": Path(".gemini/skills") / SKILL_NAME,
        "global": Path.home() / ".gemini/skills" / SKILL_NAME,
    },
}


def resolve_targets(platform: str, scope: str, repo_root: Path) -> list[Path]:
    """Resolve unique destination directories for the requested platform and scope."""
    platforms = list(PLATFORM_PATHS.keys()) if platform == "all" else [platform]
    seen: set[Path] = set()
    targets: list[Path] = []
    for name in platforms:
        rel_or_abs = PLATFORM_PATHS[name][scope]
        target = rel_or_abs if scope == "global" else (repo_root / rel_or_abs)
        resolved = target.resolve()
        if resolved not in seen:
            seen.add(resolved)
            targets.append(resolved)
    return targets


def _is_excluded_name(name: str) -> bool:
    """Return True if a file or directory name must never be packaged or installed."""
    if name in _EXCLUDED_NAMES:
        return True
    if name.startswith(".env."):
        return True
    return name.endswith(_EXCLUDED_SUFFIXES)


def _is_excluded(path: Path) -> bool:
    """Return True if any segment of path is excluded."""
    return any(_is_excluded_name(part) for part in path.parts)


def _copytree_ignore(_directory: str, entries: list[str]) -> set[str]:
    """Ignore callback for shutil.copytree."""
    return {entry for entry in entries if _is_excluded_name(entry)}


def install_skill(repo_root: Path, target: Path, *, dry_run: bool = False) -> None:
    """Copy SKILL.md, knowledge/, rules/, and portable references into target directory."""
    if dry_run:
        print(f"[DRY-RUN] Would install {SKILL_NAME} to: {target}")
        return

    target.mkdir(parents=True, exist_ok=True)
    for item in SKILL_ITEMS:
        src = repo_root / item
        dst = target / item
        if src.is_dir():
            shutil.copytree(src, dst, ignore=_copytree_ignore, dirs_exist_ok=True)
        elif src.is_file() and not _is_excluded(src):
            shutil.copy2(src, dst)
    for src_rel, dst_rel in PORTABLE_EXTRA_FILES:
        src = repo_root / src_rel
        if src.is_file():
            dst = target / dst_rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    print(f"Installed {SKILL_NAME} to: {target}")


def package_skill_zip(repo_root: Path, output_zip: Path, *, dry_run: bool = False) -> Path:
    """Package SKILL.md, knowledge/, rules/, and references into a ZIP for Claude.ai upload."""
    if dry_run:
        print(f"[DRY-RUN] Would package {SKILL_NAME} ZIP to: {output_zip}")
        return output_zip
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in SKILL_ITEMS:
            src = repo_root / item
            if src.is_dir():
                for path in sorted(src.rglob("*")):
                    if path.is_file() and not _is_excluded(path.relative_to(repo_root)):
                        arcname = Path(SKILL_NAME) / path.relative_to(repo_root)
                        zf.write(path, arcname=arcname.as_posix())
            elif src.is_file() and not _is_excluded(src.relative_to(repo_root)):
                zf.write(src, arcname=(Path(SKILL_NAME) / item).as_posix())
        for src_rel, dst_rel in PORTABLE_EXTRA_FILES:
            src = repo_root / src_rel
            if src.is_file():
                zf.write(src, arcname=(Path(SKILL_NAME) / dst_rel).as_posix())
    print(f"Packaged {SKILL_NAME} ZIP to: {output_zip}")
    return output_zip


def _parse_frontmatter(text: str) -> dict[str, str]:
    """Parse top-level scalar and folded/literal YAML frontmatter fields without external deps."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}

    fields: dict[str, str] = {}
    fm_lines = lines[1:end_idx]
    i = 0
    while i < len(fm_lines):
        line = fm_lines[i]
        if not line.strip() or line.startswith(" ") or line.startswith("\t") or ":" not in line:
            i += 1
            continue
        key, raw_val = line.split(":", 1)
        key = key.strip()
        val = raw_val.strip()
        if val in (">-", ">", "|-", "|"):
            block: list[str] = []
            i += 1
            while i < len(fm_lines) and (fm_lines[i].startswith("  ") or not fm_lines[i].strip()):
                block.append(fm_lines[i].strip())
                i += 1
            joiner = " " if val.startswith(">") else "\n"
            fields[key] = joiner.join(part for part in block if part).strip()
            continue
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        fields[key] = val
        i += 1
    return fields


def validate_skill_package(zip_path: Path) -> list[str]:
    """Validate a packaged Claude skill ZIP against Agent Skills & Claude packaging rules."""
    errors: list[str] = []
    if not zip_path.is_file():
        return [f"ZIP file not found: {zip_path}"]

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = [info.filename for info in zf.infolist() if not info.is_dir()]
        if not names:
            return ["ZIP archive is empty."]

        expected_prefix = f"{SKILL_NAME}/"
        for name in names:
            if not name.startswith(expected_prefix):
                errors.append(f"Archive entry missing root '{expected_prefix}' wrapper: {name}")
            if _is_excluded(Path(name)):
                errors.append(f"Excluded or sensitive file found in archive: {name}")

        skill_md_entry = f"{expected_prefix}SKILL.md"
        if skill_md_entry not in names:
            errors.append(f"Missing required entry: {skill_md_entry}")
            return errors

        skill_text = zf.read(skill_md_entry).decode("utf-8")
        fm = _parse_frontmatter(skill_text)
        name_val = fm.get("name", "")
        desc_val = fm.get("description", "")
        compat_val = fm.get("compatibility", "")

        if not name_val:
            errors.append("SKILL.md frontmatter missing 'name'.")
        else:
            if len(name_val) > 64:
                errors.append(f"SKILL.md 'name' exceeds 64 chars ({len(name_val)}).")
            if not _NAME_PATTERN.match(name_val):
                errors.append(f"SKILL.md 'name' must match ^[a-z0-9-]+$: {name_val!r}")
            if "claude" in name_val.lower() or "anthropic" in name_val.lower():
                errors.append(
                    f"SKILL.md 'name' must not contain 'claude' or 'anthropic': {name_val!r}"
                )

        if not desc_val:
            errors.append("SKILL.md frontmatter missing 'description'.")
        elif len(desc_val) > 1024:
            errors.append(f"SKILL.md 'description' exceeds 1024 chars ({len(desc_val)}).")

        if compat_val and len(compat_val) > 500:
            errors.append(f"SKILL.md 'compatibility' exceeds 500 chars ({len(compat_val)}).")

        if zip_path.stat().st_size > 8 * 1024 * 1024:
            errors.append(f"ZIP exceeds 8 MB portable limit ({zip_path.stat().st_size} bytes).")

        name_set = set(names)
        ref_pat = r"`((?:knowledge|rules|references|assets)/[A-Za-z0-9_./-]+)`"
        for ref in re.findall(ref_pat, skill_text):
            if f"{expected_prefix}{ref}" not in name_set:
                errors.append(f"Broken reference in SKILL.md: {ref}")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install TradeMind AI skill for AI platforms.")
    parser.add_argument(
        "--platform",
        choices=[*PLATFORM_PATHS.keys(), "all"],
        default="antigravity",
        help="Target AI platform (default: antigravity).",
    )
    parser.add_argument(
        "--scope",
        choices=["project", "global"],
        default="project",
        help="Install in current project or user home directory (default: project).",
    )
    parser.add_argument(
        "--package-zip",
        type=Path,
        default=None,
        help="Optional output .zip path for Claude.ai skill upload.",
    )
    parser.add_argument(
        "--validate-zip",
        type=Path,
        default=None,
        help="Validate an existing packaged skill .zip archive.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print target paths without copying files.",
    )
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parent.parent
    if args.validate_zip is not None:
        errors = validate_skill_package(args.validate_zip)
        if errors:
            for err in errors:
                print(f"[INVALID] {err}")
            return 1
        print(f"Validated {args.validate_zip}: OK")
        return 0
    if args.package_zip is not None:
        package_skill_zip(repo_root, args.package_zip, dry_run=args.dry_run)
        if not args.dry_run:
            errors = validate_skill_package(args.package_zip)
            if errors:
                for err in errors:
                    print(f"[INVALID] {err}")
                return 1
        return 0
    for target in resolve_targets(args.platform, args.scope, repo_root):
        install_skill(repo_root, target, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
