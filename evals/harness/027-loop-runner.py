"""Case 027: the loop. ``jotta loop`` runs the ready tasks in order, one fresh agent process per attempt."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from harness_project import FAILING, PASSING, Project

# A stand-in for the agent CLI. It reads the prompt from stdin, as the loop sends it, records the call and takes the
# next action of its plan: by default it records the task as completed with `jotta checkpoint`.
AGENT = """
import json, os, re, subprocess, sys
from pathlib import Path

prompt = sys.stdin.read()
task = re.search(r"Task: (\\S+)", prompt).group(1)
calls = Path(os.environ["FAKE_AGENT_CALLS"])
done = calls.read_text().splitlines() if calls.exists() else []
with calls.open("a") as log:
    log.write(json.dumps({"task": task, "argv": sys.argv[1:], "prompt": prompt}) + "\\n")
plan = json.loads(os.environ["FAKE_AGENT_PLAN"])
action = plan[len(done)] if len(done) < len(plan) else "complete"
jotta = [sys.executable, "-m", "jotta"]
if action == "crash":
    sys.exit(3)
if action == "block":
    blocker = "authentication-model-change: a person must approve the login model"
    subprocess.run([*jotta, "checkpoint", "--status", "blocked", "--blocker", blocker], check=True)
    sys.exit(0)
subprocess.run([*jotta, "checkpoint", "--status", "completed", "--evidence", "fake agent"], check=True)
"""


def with_agent(folder: Path, plan: list[str]) -> Project:
    """A project whose ``claude`` command is the fake agent above."""
    project = Project.create(folder)
    project.gates(smoke=[PASSING])
    bin_folder = folder / "bin"
    bin_folder.mkdir()
    script = folder / "agent.py"
    script.write_text(AGENT, encoding="utf-8")
    if os.name == "nt":
        (bin_folder / "claude.cmd").write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        launcher = bin_folder / "claude"
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        launcher.chmod(0o755)
    project.extra_env.update(
        {
            "PATH": str(bin_folder) + os.pathsep + os.environ.get("PATH", ""),
            "FAKE_AGENT_PLAN": json.dumps(plan),
            "FAKE_AGENT_CALLS": str(folder / "calls.jsonl"),
        }
    )
    return project


def calls(folder: Path) -> list[dict[str, object]]:
    path = folder / "calls.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def check_the_loop_runs_the_ready_tasks_in_order(folder: Path) -> None:
    """Each ready task gets its own agent process, in dependency order, until no task is ready."""
    project = with_agent(folder, [])
    state = project.expect(0, "loop", "--skip-init").json()
    assert (state["status"], state["stop_reason"]) == ("completed", "no task is ready"), state
    assert state["completed"] == ["F01", "F02", "F03"], state
    assert [call["task"] for call in calls(folder)] == ["F01", "F02", "F03"]
    assert all(call["argv"][:1] == ["-p"] for call in calls(folder)), calls(folder)
    assert {project.task(task)["status"] for task in ("F01", "F02", "F03")} == {"completed"}
    assert project.state("loop.json")["status"] == "completed"


def check_a_failed_attempt_is_retried_with_its_reason(folder: Path) -> None:
    """A crashed attempt is recorded, and the next attempt starts fresh and is told why the last one failed."""
    project = with_agent(folder, ["crash", "complete"])
    state = project.expect(0, "loop", "--skip-init", "--max-tasks", "1").json()
    assert [item["outcome"] for item in state["attempts"]] == ["failed", "completed"], state
    second = str(calls(folder)[1]["prompt"])
    assert "The previous attempt failed: the agent exited with code 3" in second, second
    assert any("attempt 1 of 4 failed" in item["receipt"] for item in project.task("F01")["evidence"])


def check_a_human_gate_stops_the_loop(folder: Path) -> None:
    """A task the agent blocks on a human gate stops the loop instead of moving on or retrying."""
    project = with_agent(folder, ["block"])
    state = project.expect(1, "loop", "--skip-init").json()
    assert state["status"] == "blocked" and "authentication-model-change" in state["stop_reason"], state
    assert len(calls(folder)) == 1


def check_a_red_project_never_reaches_the_agent(folder: Path) -> None:
    """With a failing smoke, the loop stops at the session start and launches no agent."""
    project = with_agent(folder, [])
    project.gates(smoke=[FAILING])
    state = project.expect(1, "loop", "--skip-init").json()
    assert state["status"] == "red", state
    assert calls(folder) == []
