"""Case 002: local mode. An autonomous local run leaves Git exactly as it found it."""

from __future__ import annotations

from pathlib import Path

from harness_project import Project


def snapshot(project: Project) -> dict[str, str]:
    return {
        "head": project.git("rev-parse", "HEAD"),
        "branches": project.git("branch", "--all", "--format=%(refname) %(objectname)"),
        "index": project.git("ls-files", "--stage"),
        "remotes": project.git("remote", "-v"),
        "history": project.git("log", "--all", "--format=%H %s"),
        "stash": project.git("stash", "list"),
    }


def check_the_local_lifecycle_leaves_git_untouched(folder: Path) -> None:
    """prepare, quality, checkpoint and finish in local mode keep HEAD, branches, index, remotes and history."""
    project = Project.create(folder)
    project.git("remote", "add", "origin", "https://example.invalid/project.git")
    before = snapshot(project)
    project.expect(0, "prepare", "F01", "--interaction", "autonomous", "--destination", "local")
    project.write("src/login.py", "def login():\n    return True\n")
    project.run("quality", "smoke")
    project.expect(0, "checkpoint", "--status", "completed", "--evidence", "smoke passed")
    project.expect(0, "finish", "--status", "completed-local", "--evidence", "smoke passed")
    assert snapshot(project) == before, "the local run changed Git"


def check_the_feature_receives_local_completion_evidence(folder: Path) -> None:
    """The feature and the run end completed-local, and the feature keeps every evidence receipt."""
    project = Project.create(folder)
    project.expect(0, "prepare", "F01", "--interaction", "autonomous", "--destination", "local")
    project.expect(0, "checkpoint", "--status", "completed", "--evidence", "smoke passed")
    project.expect(0, "finish", "--status", "completed-local", "--evidence", "final verification passed")
    task = project.task("F01")
    assert task["status"] == "completed-local", task
    receipts = [item["receipt"] for item in task["evidence"]]
    assert receipts == ["smoke passed", "final verification passed"], receipts
    run = project.state("current-run.json")
    assert (run["status"], run["destination"], run["merge_sha"]) == ("completed-local", "local", None), run
