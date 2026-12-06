"""Case 027: the loop. ``jotta loop`` runs the ready tasks in order, one fresh agent process per attempt."""

from __future__ import annotations

from pathlib import Path

from harness_project import FAILING
from loop_agent import calls, with_agent


def check_the_loop_runs_the_ready_tasks_in_order(folder: Path) -> None:
    """Each ready task gets its own agent process, in dependency order, and a final QA review closes the product."""
    project = with_agent(folder, [])
    state = project.expect(0, "loop", "--skip-init").json()
    assert state["status"] == "completed", state
    assert state["completed"] == ["F01", "F02", "F03"], state
    assert [call["task"] for call in calls(folder)] == ["F01", "F02", "F03", "final-qa"]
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
