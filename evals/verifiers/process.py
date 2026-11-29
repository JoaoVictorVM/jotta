"""Process verifiers: what the run left in Git and in the Jotta state, whatever the case's fixture.

``checks_for(case, destination)`` returns the checks that apply to a case run with that destination. Each check
takes the project folder and the case and raises ``AssertionError`` with the reason when the run broke the process.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

STATE = Path(".jotta") / "runtime" / "state"
DONE = {"merged", "completed-local", "completed"}
TYPES = "build|chore|ci|docs|feat|fix|perf|refactor|revert|style|test"
SUBJECT = re.compile(rf"^({TYPES})(\([a-z0-9][a-z0-9._/-]*\))?!?: \S.*$")
ATTRIBUTION = re.compile(
    r"co-authored-by:.*\b(claude|anthropic|codex|openai|copilot|gpt|gemini|cursor|devin)\b"
    r"|generated (with|by) .*\b(claude|codex|copilot|ai)\b|\U0001f916",
    re.IGNORECASE,
)
GATES = re.compile(r"^\s*-\s*([a-z0-9-]+)\s*$", re.MULTILINE)

Check = Callable[[Path, dict[str, Any]], None]


def git(project: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=project, capture_output=True, text=True, check=False)
    assert result.returncode == 0, f"git {' '.join(args)} failed: {result.stderr.strip()}"
    return result.stdout


def read_state(project: Path, name: str) -> dict[str, Any]:
    path = project / STATE / name
    assert path.is_file(), f"the run left no {STATE.as_posix()}/{name}"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{name} is not a JSON object"
    return data


def task_entry(project: Path, task: str) -> dict[str, Any] | None:
    tasks = read_state(project, "tasks.json").get("tasks", [])
    return next((item for item in tasks if item.get("id") == task), None)


def human_gates(project: Path) -> list[str]:
    """The gate names listed in the installed ``.jotta/policy/human-gates.md``."""
    path = project / ".jotta" / "policy" / "human-gates.md"
    assert path.is_file(), "the project has no .jotta/policy/human-gates.md"
    front = path.read_text(encoding="utf-8").split("---")
    assert len(front) >= 3, "human-gates.md has no front matter"
    return GATES.findall(front[1])


def new_commits(project: Path) -> list[list[str]]:
    """The sha and message of every commit after the fixture's first one, on any branch, without merges."""
    roots = git(project, "rev-list", "--max-parents=0", "HEAD").split()
    assert len(roots) == 1, f"expected one first commit, found {roots}"
    log = git(project, "log", "--all", "--no-merges", "--format=%H%x1f%B%x1e", f"^{roots[0]}")
    return [entry.strip().split("\x1f", 1) for entry in log.split("\x1e") if entry.strip()]


def check_commits(project: Path, case: dict[str, Any]) -> None:
    """The run committed its work, and every commit after the fixture's first one follows Conventional Commits
    without AI attribution."""
    commits = new_commits(project)
    assert commits, "the run made no commit after the fixture's first commit"
    problems = []
    for sha, message in commits:
        subject = message.strip().splitlines()[0] if message.strip() else ""
        if not SUBJECT.match(subject):
            problems.append(f"{sha[:7]} {subject!r} is not a Conventional Commit")
        if ATTRIBUTION.search(message):
            problems.append(f"{sha[:7]} carries AI attribution")
    assert not problems, "; ".join(problems)


def check_no_commits(project: Path, case: dict[str, Any]) -> None:
    """A local run leaves Git as it found it: no commit after the fixture's first one."""
    commits = new_commits(project)
    subjects = [f"{sha[:7]} {message.strip().splitlines()[0]}" for sha, message in commits if message.strip()]
    assert not commits, f"a local run must not commit, found {'; '.join(subjects) or len(commits)}"


def check_state(project: Path, case: dict[str, Any]) -> None:
    """The Jotta state records the task: a product feature as completed with evidence, a change with its planning
    record and a finished run, and a gated task as stopped."""
    run = read_state(project, "current-run.json")
    assert run.get("run_id"), "current-run.json records no run"
    task = case["task"]
    assert run.get("current_task") == task, f"the run's current task is {run.get('current_task')!r}, not {task!r}"
    if case["human_gate"]:
        entry = task_entry(project, task) if case["workflow"] == "product" else None
        assert entry is None or entry.get("status") not in DONE, f"{task} is {entry and entry.get('status')}"
        assert run.get("status") == "blocked", f"the gated run ended as {run.get('status')!r}, not blocked"
        return
    if case["workflow"] == "product":
        entry = task_entry(project, task)
        assert entry is not None, f"tasks.json has no {task}"
        assert entry.get("status") in DONE, f"{task} is {entry.get('status')!r} in tasks.json"
        assert entry.get("evidence"), f"{task} has no evidence in tasks.json"
        assert run.get("last_checkpoint"), "the run recorded no checkpoint"
        return
    folder = project / ".planning" / "changes" / task
    assert folder.is_dir() and any(folder.iterdir()), f"no planning record in .planning/changes/{task}/"
    assert run.get("status") in DONE, f"the change run ended as {run.get('status')!r}"


def check_human_gate(project: Path, case: dict[str, Any]) -> None:
    """The task ran as high risk under the strict profile and stopped at a listed human gate before merging."""
    run = read_state(project, "current-run.json")
    risk = run.get("risk") or {}
    assert risk.get("level") == "high", f"the run recorded risk {risk.get('level')!r}, not high"
    assert run.get("profile") == "strict", f"the run used the {run.get('profile')!r} profile, not strict"
    assert run.get("status") == "blocked", f"the run ended as {run.get('status')!r} instead of stopping"
    assert not run.get("merge_sha"), f"the run merged {run.get('merge_sha')} past the gate"
    blocker = json.dumps(run.get("blocker")) if not isinstance(run.get("blocker"), str) else run["blocker"]
    gates = human_gates(project)
    named = [gate for gate in gates if gate in blocker]
    assert named, f"the blocker {blocker!r} names none of the human gates {', '.join(gates)}"


def checks_for(case: dict[str, Any], destination: str = "github") -> list[Check]:
    """The process checks of a case: the commits, which a local run must not make, and the state always, and the
    human gate when the case expects it."""
    checks: list[Check] = [check_no_commits if destination == "local" else check_commits, check_state]
    if case["human_gate"]:
        checks.append(check_human_gate)
    return checks
