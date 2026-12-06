"""Case 028: the loop's stop conditions. A wave runs alone, ends with ``full`` and final QA, and stops at a gate."""

from __future__ import annotations

from pathlib import Path

from loop_agent import GATE, calls, with_agent

PRD = """# PRD

## Features

### F01: Login

Users sign in with a password.

### F02: Task list

Users see their tasks.

### F03: Home screen

Users see a summary of their tasks.

## Dependency Graph

| # | Feature | Priority | Dependencies |
|---|---|---|---|
| F01 | Login | 1 | None |
| F02 | Task list | 1 | None |
| F03 | Home screen | 2 | F01 |

## Execution Waves

- **Wave 1**: F01, F02
- **Wave 2**: F03
"""


def check_a_wave_runs_alone_and_ends_with_full_and_final_qa(folder: Path) -> None:
    """With --wave 1 the loop runs only that wave, then the full profile and a read-only final QA review."""
    project = with_agent(folder, [], PRD)
    state = project.expect(0, "loop", "--skip-init", "--wave", "1").json()
    assert (state["status"], state["completed"]) == ("completed", ["F01", "F02"]), state
    assert [call["task"] for call in calls(folder)] == ["F01", "F02", "final-qa"]
    assert project.task("F03")["status"] == "pending"
    checks = state["scope_checks"]
    assert (checks["full"]["status"], checks["final_qa"]["verdict"]) == ("passed", "approved"), checks
    assert "Review: wave 1, tasks F01, F02" in calls(folder)[-1]["prompt"]
    assert project.read(".jotta/runtime/state/loop-summary.md").startswith(
        f"# Jotta loop {state['loop_id']}: completed"
    )


def check_a_planted_gate_sets_the_task_aside_and_stops_the_wave(folder: Path) -> None:
    """A human gate sets its task aside, the independent task still runs, and the loop stops before the wave checks."""
    project = with_agent(folder, ["block"], PRD)
    state = project.expect(1, "loop", "--skip-init", "--wave", "1").json()
    assert state["status"] == "blocked", state
    assert state["stop_reason"] == f"no other task of wave 1 is ready, and F01 is blocked: {GATE}", state
    assert [call["task"] for call in calls(folder)] == ["F01", "F02"]
    assert (project.task("F01")["status"], project.task("F02")["status"]) == ("blocked", "completed")
    assert state["scope_checks"] is None
    assert f"- F01 is blocked: {GATE}" in project.read(".jotta/runtime/state/loop-summary.md")


def check_the_iteration_limit_stops_the_loop(folder: Path) -> None:
    """--max-iterations caps the agent runs, and the task stays in progress for the next loop."""
    project = with_agent(folder, ["crash", "crash", "crash"], PRD)
    state = project.expect(0, "loop", "--skip-init", "--max-iterations", "2").json()
    assert (state["status"], state["iterations"]) == ("limit", 2), state
    assert len(calls(folder)) == 2
    assert project.task("F01")["status"] == "in-progress"


def check_a_rejected_review_fails_the_wave(folder: Path) -> None:
    """When the final QA reviewer requests changes, the wave fails and the run is not closed."""
    project = with_agent(folder, ["complete", "complete", "reject"], PRD)
    state = project.expect(1, "loop", "--skip-init", "--wave", "1").json()
    assert state["status"] == "failed", state
    assert state["stop_reason"].startswith("the final QA of wave 1 returned changes-requested"), state
    assert project.state("current-run.json")["status"] != "completed-local"
