"""Guided first-time setup and safe diagnostic check for TradeMind AI."""

from __future__ import annotations

import argparse
import importlib
import shutil
import sys
from pathlib import Path

from trademind.core.runtime import (
    check_runtime_health,
    initialize_runtime_storage,
    verify_optional_mcp_available,
)


def run_setup(*, state_dir: Path, env_file: Path, env_example: Path, check_only: bool) -> int:
    """Validate Python, dependencies, config, and storage without requiring API keys."""
    if sys.version_info.major < 3 or (
        sys.version_info.major == 3 and sys.version_info.minor < 11
    ):
        print(f"[ERROR] Python 3.11+ is required (found {sys.version.split()[0]}).")
        return 1
    print(f"[OK] Python {sys.version.split()[0]}")

    for pkg in ("httpx", "pydantic", "pydantic_settings"):
        try:
            importlib.import_module(pkg)
            print(f"[OK] Dependency '{pkg}' installed")
        except ImportError:
            print(f"[ERROR] Missing required dependency '{pkg}'. Run: pip install -e .")
            return 1

    mcp_info = verify_optional_mcp_available()
    if mcp_info["mcp_installed"]:
        print("[OK] Optional MCP server support installed")
    else:
        print(f"[INFO] Optional MCP extra not installed ({mcp_info['install_hint']})")

    if not check_only and not env_file.exists() and env_example.is_file():
        shutil.copy2(env_example, env_file)
        print(f"[OK] Created {env_file} from {env_example} (paper mode defaults)")
    elif env_file.exists():
        print(f"[OK] Found existing {env_file}")

    if not check_only:
        initialize_runtime_storage(state_dir)
    health = check_runtime_health(state_dir=state_dir)
    print(f"[OK] Runtime ready: {health.runtime_ready}")
    print(f"[OK] Execution mode: {health.execution_mode} (live={health.live_trading_enabled})")
    print(
        f"[INFO] Configured providers: "
        f"{health.providers_configured or ['none (public/offline defaults only)']}"
    )
    return 0 if health.runtime_ready else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Guided first-time setup for TradeMind AI.")
    parser.add_argument("--state-dir", type=Path, default=Path("data"))
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args(argv)

    root = Path(__file__).resolve().parent.parent
    return run_setup(
        state_dir=args.state_dir,
        env_file=root / ".env",
        env_example=root / ".env.example",
        check_only=args.check_only,
    )


if __name__ == "__main__":
    raise SystemExit(main())
