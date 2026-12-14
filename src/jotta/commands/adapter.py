"""The ``jotta adapter`` command."""

from __future__ import annotations

import argparse
from collections.abc import Callable

from jotta.adapters import claude, codex, opencode, permissions
from jotta.adapters.common import AdapterPlan, adapter_mode, apply_adapter, set_adapter_mode
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, print_json

EXIT_OK = 0
EXIT_BLOCKED = 2
PLANNERS: dict[str, Callable[[ProjectPaths, str | None], AdapterPlan]] = {
    "claude": claude.plan_adapter,
    "codex": codex.plan_adapter,
    "opencode": opencode.plan_adapter,
}
MODE_PLANNERS: dict[str, Callable[[ProjectPaths, str | None, str | None], AdapterPlan]] = {
    "claude": claude.plan_adapter,
    "codex": codex.plan_adapter,
}
AGENT_DIRECTORIES = {"claude": ".claude", "codex": ".codex", "opencode": ".opencode"}


def configure(paths: ProjectPaths, agent: str, profile: str | None = None) -> JSONDict:
    """Write the configuration of ``agent`` unless an existing hook file cannot be merged."""
    plan = PLANNERS[agent](paths, profile)
    if plan.error is None:
        apply_adapter(plan)
    return plan.summary()


def outdated(paths: ProjectPaths) -> list[str]:
    """The agents whose generated configuration differs from what the harness and the active profile produce."""
    stale = []
    for agent, directory in AGENT_DIRECTORIES.items():
        if not (paths.root / directory).is_dir():
            continue
        plan = PLANNERS[agent](paths, None)
        if plan.error is None and (plan.writes or plan.removes):
            stale.append(agent)
    return stale


def run(paths: ProjectPaths, args: argparse.Namespace) -> int:
    profile = args.profile or permissions.active_profile(paths)
    mode = getattr(args, "mode", None)
    if mode and args.agent not in MODE_PLANNERS:
        print_json({"status": "blocked", "message": "--mode applies only to the claude and codex adapters"})
        return EXIT_BLOCKED
    plan = MODE_PLANNERS[args.agent](paths, profile, mode) if mode else PLANNERS[args.agent](paths, profile)
    summary = {"profile": profile, **({"mode": mode} if mode else {}), **plan.summary()}
    if plan.error:
        print_json({"status": "blocked", "message": "no files were written", **summary})
        return EXIT_BLOCKED
    if args.dry_run:
        print_json({"status": "dry-run", **summary})
        return EXIT_OK
    if mode and mode != adapter_mode(paths, args.agent):
        set_adapter_mode(paths, args.agent, mode)
    apply_adapter(plan)
    print_json({"status": "configured", **summary})
    return EXIT_OK
