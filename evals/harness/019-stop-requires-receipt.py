"""Case 019: stop requires a quality receipt. An active task cannot end its turn without a passing receipt."""

from __future__ import annotations

import json
from pathlib import Path

from harness_project import PASSING, PYTHON, Project

PRD = """# PRD

## Dependency Graph

| # | Feature | Priority | Dependencies |
|---|---|---|---|
| F01 | Home screen | 1 | None |
"""
BLOCK, ALLOW = 2, 0
# Passes once the file ``fixed`` exists, so a check can repair the failure without editing the pinned gates.
FIXABLE = f"{PYTHON} -c \"import pathlib, sys; sys.exit(0 if pathlib.Path('fixed').exists() else 1)\""


def active(folder: Path, *smoke: str) -> Project:
    """A task prepared on a verified project, whose smoke profile then becomes ``smoke``."""
    project = Project.create(folder, PRD)
    project.gates(smoke=[PASSING])
    project.expect(0, "quality", "smoke")
    project.expect(0, "prepare", "F01")
    project.gates(smoke=list(smoke))
    return project


def check_a_missing_receipt_keeps_the_agent_working(folder: Path) -> None:
    """Without a receipt, the stop is refused and the message names jotta quality smoke."""
    project = active(folder, PASSING)
    refused = project.stop()
    assert refused.code == BLOCK, refused
    assert "jotta quality smoke" in refused.err, refused.err
    assert "jotta checkpoint --status blocked" in refused.err, refused.err


def check_only_a_passing_receipt_releases_the_stop(folder: Path) -> None:
    """A failed receipt still refuses the stop; a passing one releases it."""
    project = active(folder, FIXABLE)
    project.expect(1, "quality", "smoke")
    refused = project.stop()
    assert refused.code == BLOCK and "failed" in refused.err, refused
    project.write("fixed", "")
    project.expect(0, "quality", "smoke")
    assert project.stop().code == ALLOW


def check_an_edit_after_the_receipt_needs_a_new_one(folder: Path) -> None:
    """An edit the post-edit check did not cover, because it came inside the debounce window, makes the receipt
    stale until the profile runs again."""
    project = active(folder, PASSING)
    project.expect(0, "quality", "smoke")
    assert project.stop().code == ALLOW
    edit = {"tool_name": "Edit", "tool_input": {"file_path": str(project.root / "src" / "home.py")}}
    for version in ("x = 1\n", "x = 2\n"):
        project.write("src/home.py", version)
        assert project.hook("post-tool-use", edit).code == ALLOW
    refused = project.stop()
    assert refused.code == BLOCK and "since its last code edit" in refused.err, refused
    project.expect(0, "quality", "smoke")
    assert project.stop().code == ALLOW


def check_a_blocked_checkpoint_lets_the_agent_explain(folder: Path) -> None:
    """When the failure cannot be fixed, a blocked checkpoint with the reason lets the agent stop."""
    project = active(folder, FIXABLE)
    project.expect(1, "quality", "smoke")
    project.expect(0, "checkpoint", "--status", "blocked", "--blocker", "the linter needs a new rule")
    assert project.stop().code == ALLOW
    run = project.state("current-run.json")
    assert (run["status"], run["blocker"]) == ("blocked", "the linter needs a new rule"), json.dumps(run)
