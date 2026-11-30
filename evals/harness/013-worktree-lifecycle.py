"""Case 013: Orca worktree lifecycle. An autonomous GitHub run needs a worktree, records it and removes it safely.

A scripted Orca command line stands in for Orca: it answers like Orca and logs every call it receives.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from harness_project import Project

ORCA = """
import json, sys
from pathlib import Path
args = sys.argv[1:]
log = Path(__file__).with_name("orca-calls.jsonl")
with log.open("a", encoding="utf-8") as handle:
    handle.write(json.dumps(args) + "\\n")
if args[:2] == ["worktree", "create"]:
    result = {"id": "wt-1", "path": str(Path(__file__).parent / "worktree"), "branch": "feat/login",
              "launch": {"outcome": {"handle": "term-1", "kind": "terminal"}, "prompt": {"outcome": "sent"}}}
    print(json.dumps({"result": result}))
else:
    print(json.dumps({"ok": True}))
"""
GITHUB = ("--interaction", "autonomous", "--destination", "github")


def with_orca(folder: Path) -> tuple[Project, Path]:
    project = Project.create(folder)
    script = folder / "orca.py"
    script.write_text(ORCA, encoding="utf-8")
    project.extra_env["ORCA_CLI_COMMAND"] = f"{sys.executable} {script}"
    return project, folder / "orca-calls.jsonl"


def calls(log: Path) -> list[list[str]]:
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def check_a_failed_worktree_creation_stops_the_run(folder: Path) -> None:
    """Without Orca, the run blocks instead of continuing in the main checkout."""
    project = Project.create(folder)
    project.extra_env["ORCA_CLI_COMMAND"] = str(folder / "missing-orca")
    result = project.expect(2, "prepare", "F01", *GITHUB)
    assert result.json()["status"] == "blocked", result.out
    run = project.state("current-run.json")
    assert run["status"] == "blocked" and run["worktree"] is None, run
    assert "Orca CLI unavailable" in run["blocker"], run["blocker"]


def check_the_worktree_is_created_and_recorded(folder: Path) -> None:
    """The guide is loaded first, the worktree has no parent and a visible terminal, and its id, path and handle are
    recorded."""
    project, log = with_orca(folder)
    project.expect(0, "prepare", "F01", *GITHUB)
    made = calls(log)
    assert made[0][:3] == ["skills", "get", "orca-cli"], made
    create = made[1]
    assert create[:2] == ["worktree", "create"], made
    assert "--no-parent" in create and create[create.index("--surface") + 1] == "terminal", create
    run: dict[str, Any] = project.state("current-run.json")
    worker = run["workers"][0]
    assert (run["worktree"], run["branch"], run["status"]) == ("wt-1", "feat/login", "running"), run
    assert (worker["worktree_id"], worker["handle"]) == ("wt-1", "term-1"), worker
    assert worker["worktree_path"].endswith("worktree"), worker


def check_cleanup_waits_for_the_merge_and_closes_terminals_first(folder: Path) -> None:
    """Cleanup needs the merge SHA and a clean confirmation, closes the terminals before removing the worktree and
    deletes the branch only with safe deletion."""
    project, log = with_orca(folder)
    project.expect(0, "prepare", "F01", *GITHUB)
    for attempt in (
        ("finish", "--status", "merged", "--merge-sha", "abc123", "--cleanup"),
        ("finish", "--status", "blocked", "--cleanup", "--worktree-clean"),
    ):
        refused = project.expect(2, *attempt)
        assert "cleanup requires merged status" in refused.out, refused.out
    assert not [call for call in calls(log) if call[0] in {"terminal", "worktree"} and call[1] in {"close", "rm"}]
    project.git("branch", "feat/login")
    project.git("switch", "-q", "feat/login")
    project.write("src/unmerged.py", "x = 1\n")
    project.git("add", "src/unmerged.py")
    project.git("commit", "-qm", "feat: trabalho nao integrado")
    project.git("switch", "-q", "-")
    project.expect(0, "finish", "--status", "merged", "--merge-sha", "abc123", "--cleanup", "--worktree-clean")
    made = calls(log)
    order = [call[:2] for call in made if call[0] in {"terminal", "worktree"} and call[1] in {"close", "rm"}]
    assert order == [["terminal", "close"], ["worktree", "rm"]], made
    assert "feat/login" in project.git("branch", "--list", "feat/login"), "an unmerged branch was force-deleted"
    run = project.state("current-run.json")
    assert "branch_warning" in run["cleanup"], run["cleanup"]
