"""Install TradeMind AI skill files into supported AI agent platforms."""

from __future__ import annotations

import argparse
import shutil
import zipfile
from pathlib import Path

SKILL_NAME = "trademind-ai"
SKILL_ITEMS = ("SKILL.md", "knowledge", "rules")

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


def install_skill(repo_root: Path, target: Path, *, dry_run: bool = False) -> None:
    """Copy SKILL.md, knowledge/, and rules/ into target directory."""
    if dry_run:
        print(f"[DRY-RUN] Would install {SKILL_NAME} to: {target}")
        return

    target.mkdir(parents=True, exist_ok=True)
    for item in SKILL_ITEMS:
        src = repo_root / item
        dst = target / item
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
    print(f"Installed {SKILL_NAME} to: {target}")


def package_skill_zip(repo_root: Path, output_zip: Path, *, dry_run: bool = False) -> Path:
    """Package SKILL.md, knowledge/, and rules/ into a ZIP for Claude.ai upload."""
    if dry_run:
        print(f"[DRY-RUN] Would package {SKILL_NAME} ZIP to: {output_zip}")
        return output_zip
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in SKILL_ITEMS:
            src = repo_root / item
            if src.is_dir():
                for path in sorted(src.rglob("*")):
                    if path.is_file():
                        arcname = Path(SKILL_NAME) / path.relative_to(repo_root)
                        zf.write(path, arcname=arcname.as_posix())
            elif src.is_file():
                zf.write(src, arcname=(Path(SKILL_NAME) / item).as_posix())
    print(f"Packaged {SKILL_NAME} ZIP to: {output_zip}")
    return output_zip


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
        "--dry-run",
        action="store_true",
        help="Print target paths without copying files.",
    )
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parent.parent
    if args.package_zip is not None:
        package_skill_zip(repo_root, args.package_zip, dry_run=args.dry_run)
        return 0
    for target in resolve_targets(args.platform, args.scope, repo_root):
        install_skill(repo_root, target, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
