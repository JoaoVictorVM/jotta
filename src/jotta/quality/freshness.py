"""Decide whether the last smoke receipt still vouches for the project, before ``jotta prepare`` starts a new task.

The newest receipt of the ``smoke`` profile, or of a stronger one, vouches for the project when it passed, ran the
commands the pinned quality gates have now, checked the same files that are on disk now, and is not older than the
configured age. Otherwise a new task waits until the project is checked again, so no feature is built on top of a
broken or unverified state.
"""

from __future__ import annotations

import time

from jotta.core.git import tree_fingerprint
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, load_json
from jotta.hooks.completion import accepted_profiles, latest_receipt, ran_pinned_commands
from jotta.hooks.smoke import state_path as post_edit_state_path

DEFAULTS: JSONDict = {"require_green_smoke": True, "smoke_max_age_minutes": 240}
BLOCKING = {"red", "stale", "missing"}
FIX = (
    "Run `jotta session start` or `jotta quality smoke`, fix any failure, and prepare the task again once the smoke "
    "passes."
)


def settings(gates: JSONDict) -> JSONDict:
    configured = gates.get("prepare")
    return {**DEFAULTS, **(configured if isinstance(configured, dict) else {})}


def outcome(status: str, reason: str, receipt: str | None = None) -> JSONDict:
    result: JSONDict = {"status": status, "reason": reason, "receipt": receipt}
    if status in BLOCKING:
        result["instruction"] = FIX
    return result


def smoke_gate(paths: ProjectPaths, gates: JSONDict) -> JSONDict:
    """``green``, ``unverified`` or ``off`` let a new task start; ``red``, ``stale`` and ``missing`` do not."""
    config = settings(gates)
    if not config["require_green_smoke"]:
        return outcome("off", "the prepare section of gates.json turns the check off")
    profiles = gates.get("profiles") or {}
    if not profiles.get("smoke"):
        return outcome("unverified", "the smoke profile has no commands, so nothing verifies the project")
    # A stronger profile without commands only writes a skipped receipt, which says nothing about the project.
    found = latest_receipt(paths, {name for name in accepted_profiles("smoke") if profiles.get(name)}, 0.0)
    if found is None:
        return outcome("missing", "there is no smoke receipt yet")
    receipt, path = found
    where = paths.relative(path)
    if not ran_pinned_commands(receipt, gates):
        return outcome("stale", "the last receipt ran other commands than the pinned quality gates have now", where)
    if receipt.get("status") != "passed":
        return outcome(
            "red", f"the last `{receipt.get('profile')}` receipt has status `{receipt.get('status')}`", where
        )
    written = path.stat().st_mtime
    max_age = config["smoke_max_age_minutes"]
    if max_age is not None and time.time() - written > float(max_age) * 60:
        return outcome("stale", f"the last receipt is older than {max_age} minutes", where)
    recorded, current = receipt.get("tree"), tree_fingerprint(paths.root)
    if recorded and current:
        if recorded != current:
            return outcome("stale", "the files changed since the last receipt", where)
    elif written < float(load_json(post_edit_state_path(paths), {}).get("last_edit_at") or 0.0):
        return outcome("stale", "the code was edited after the last receipt", where)
    return outcome("green", "the last receipt passed on the current files", where)
