"""The ``jotta install`` command."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from jotta.adapters import mcp
from jotta.adapters.common import set_adapter_mode
from jotta.commands import adapter
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, print_json
from jotta.install.installer import InstallRefusedError, apply_install, plan_install
from jotta.quality import detect, init_script

EXIT_OK = 0
EXIT_BLOCKED = 2

Confirm = Callable[[str], bool]


def ask(question: str) -> bool:
    """Ask a yes or no question on the terminal; anything but yes is a no."""
    if not sys.stdin.isatty():
        return False
    # The prompt goes to stderr so that stdout carries only the JSON report; EOF reads as an empty answer.
    sys.stderr.write(f"{question} [y/N] ")
    sys.stderr.flush()
    return sys.stdin.readline().strip().lower() in {"y", "yes", "s", "sim"}


def configure_quality(target: Path) -> JSONDict:
    """Fill the quality profiles of the new installation from the detected stack, keeping edited profiles."""
    paths = ProjectPaths(target)
    detection = detect.plan_detection(paths)
    detect.apply_detection(paths, detection)
    return {**detection.summary(), "init_scripts": init_script.write_scripts(paths, detection.stacks)}


def chosen_servers(args: argparse.Namespace, confirm: Confirm) -> list[str]:
    """The MCP servers to add: the ``--mcp`` flags, or one question per server on a terminal."""
    if getattr(args, "no_mcp", False):
        return []
    flags = getattr(args, "mcp", None)
    if flags:
        return list(mcp.SERVERS) if "all" in flags else list(flags)
    return [name for name in mcp.SERVERS if confirm(f"Add the MCP server for {mcp.PURPOSES[name]} to .mcp.json?")]


def run(args: argparse.Namespace, confirm: Confirm = ask) -> int:
    target = Path(args.target or Path.cwd())
    try:
        plan = plan_install(target, git_exclude=not args.no_git_exclude)
    except InstallRefusedError as exc:
        print_json({"status": "refused", "reason": str(exc)}, indent=None)
        return EXIT_BLOCKED

    summary = plan.summary()
    if args.dry_run:
        print_json({"status": "dry-run", **summary})
        return EXIT_OK

    if plan.conflicts and not args.force_overwrite:
        print_json(
            {
                "status": "conflict",
                "message": "no files were written; merge the listed paths or use --force-overwrite",
                **summary,
            }
        )
        return EXIT_BLOCKED

    if plan.conflicts and not args.yes:
        question = f"Overwrite {len(plan.conflicts)} existing file(s) in {plan.target}?"
        if not confirm(question):
            print_json({"status": "cancelled", "message": "overwrite was not confirmed; use --yes", **summary})
            return EXIT_BLOCKED

    apply_install(plan)
    for agent in ("claude", "codex"):
        if getattr(args, f"{agent}_plugin", False):
            set_adapter_mode(ProjectPaths(plan.target), agent, "plugin")
    servers = chosen_servers(args, confirm)
    print_json(
        {
            "status": "installed",
            "overwritten": summary["conflicts"],
            **summary,
            "quality": configure_quality(plan.target),
            "claude": adapter.configure(ProjectPaths(plan.target), "claude"),
            "codex": adapter.configure(ProjectPaths(plan.target), "codex"),
            "opencode": adapter.configure(ProjectPaths(plan.target), "opencode"),
            "mcp": mcp.add_servers(ProjectPaths(plan.target), servers, git_exclude=not args.no_git_exclude),
        }
    )
    return EXIT_OK
