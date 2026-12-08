"""Case 030: the app per checkout and the final QA in the browser. The reviewer checks a UI criterion in the app."""

from __future__ import annotations

from pathlib import Path

from harness_project import PYTHON, Project
from loop_agent import calls, with_agent

SERVE = f"{PYTHON} -m http.server {{port}} --bind 127.0.0.1 --directory site"
PAGE = "<html><body><h1>Task list</h1><ul><li>Buy milk</li></ul></body></html>\n"


def serving(project: Project, page: str = PAGE) -> Project:
    """Serve ``site/`` with app.start, as the project's app."""
    config = project.read(".jotta/config.yaml").replace("  start: null", f"  start: {SERVE}")
    project.write(".jotta/config.yaml", config)
    project.write("site/index.html", page)
    return project


def check_each_checkout_runs_its_app_on_its_own_port(folder: Path) -> None:
    """jotta app start serves the project and a worktree on different ports, and logs returns the compact log."""
    project = serving(with_agent(folder, []))
    worktree = folder / "worktrees" / "f01"
    (worktree / "site").mkdir(parents=True)
    (worktree / "site" / "index.html").write_text(PAGE.replace("Task list", "F01 list"), encoding="utf-8")
    try:
        main = project.expect(0, "app", "start").json()
        other = project.expect(0, "app", "start", "--cwd", str(worktree)).json()
        assert (main["name"], other["name"], main["responding"]) == ("main", "f01", True), (main, other)
        assert main["port"] != other["port"], (main, other)
        logs = project.expect(0, "app", "logs", "f01").json()
        assert logs["log"] == ".jotta/runtime/logs/app/f01.log", logs
    finally:
        project.expect(0, "app", "stop", "--all")
    assert project.expect(0, "app", "status").json()["apps"] == []


def check_the_final_qa_checks_a_ui_criterion_in_the_app(folder: Path) -> None:
    """At the end of the scope the loop starts the app, gives the reviewer a browser and records its UI check."""
    project = serving(with_agent(folder, []))
    state = project.expect(0, "loop", "--skip-init").json()
    review = state["scope_checks"]["final_qa"]
    assert (review["verdict"], review["ui_checks"]) == ("approved", {"total": 1, "failed": 0}), review
    assert review["app"]["status"] == "running", review
    reviewer = calls(folder)[-1]
    assert "--mcp-config" in reviewer["argv"] and "mcp__playwright" in reviewer["argv"], reviewer["argv"]
    assert project.state("apps.json")["apps"] == {}


def check_a_failed_ui_check_fails_the_scope(folder: Path) -> None:
    """A page without the task list fails the reviewer's UI check, so the scope fails and the run stays open."""
    project = serving(with_agent(folder, []), "<html><body><p>Coming soon</p></body></html>\n")
    state = project.expect(1, "loop", "--skip-init").json()
    assert state["status"] == "failed", state
    assert state["scope_checks"]["final_qa"]["ui_checks"] == {"total": 1, "failed": 1}, state
    assert project.state("current-run.json")["status"] != "completed-local"
