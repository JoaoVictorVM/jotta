"""Case 014: compact quality evidence. A long log stays on disk and the answer carries a bounded excerpt."""

from __future__ import annotations

from pathlib import Path

from harness_project import FAILING, PASSING, PYTHON, Project

NOISY = f"{PYTHON} -c \"[print(f'line {{i}}') for i in range(500)]\""


def check_a_long_log_is_saved_and_summarized(folder: Path) -> None:
    """The full output goes to .jotta/runtime/logs, and the answer has the status, duration, command, log path and at
    most 40 lines."""
    project = Project.create(folder)
    project.gates(smoke=[NOISY])
    result = project.expect(0, "quality", "smoke")
    data = result.json()
    assert data["status"] == "passed", data
    assert isinstance(data["duration_seconds"], (int, float)), data
    [command] = data["commands"]
    assert command["command"] == NOISY and command["exit_code"] == 0, command
    assert isinstance(command["duration_seconds"], (int, float)), command
    assert command["full_log"].startswith(".jotta/runtime/logs/"), command
    log = project.read(command["full_log"]).splitlines()
    assert len(log) == 500 and log[-1] == "line 499", len(log)
    summary = command["summary"]
    assert len(summary) <= 40, len(summary)
    assert summary[0] == "... 461 lines omitted; see log_path in the receipt", summary[0]
    assert summary[-1] == "line 499", summary[-1]
    assert len(result.out) < 4000, f"the answer has {len(result.out)} characters"
    assert project.data(data["receipt"])["status"] == "passed"


def check_the_profile_stops_at_the_first_failure(folder: Path) -> None:
    """The first failing command ends the profile, and the commands after it never run."""
    project = Project.create(folder)
    marker = folder / "ran.txt"
    project.gates(smoke=[PASSING, FAILING, f"{PYTHON} -c \"open(r'{marker}', 'w').write('x')\""])
    data = project.expect(1, "quality", "smoke").json()
    assert data["status"] == "failed", data
    assert [item["exit_code"] for item in data["commands"]] == [0, 1], data["commands"]
    assert not marker.exists(), "a command after the failure ran"
