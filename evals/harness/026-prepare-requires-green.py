"""Case 026: prepare requires a green smoke. A new task waits until the last smoke receipt vouches for the files."""

from __future__ import annotations

from pathlib import Path

from harness_project import FAILING, PASSING, Project


def smoke_status(project: Project, task: str, code: int) -> str:
    result = project.expect(code, "prepare", task)
    return str(result.json()["smoke"]["status"])


def check_a_missing_or_failed_smoke_blocks_a_new_task(folder: Path) -> None:
    """Without a receipt the task is refused as missing, and after a failed smoke as red."""
    project = Project.create(folder)
    project.gates(smoke=[PASSING])
    assert smoke_status(project, "F01", 1) == "missing"
    project.gates(smoke=[FAILING])
    project.expect(1, "quality", "smoke")
    assert smoke_status(project, "F01", 1) == "red"


def check_a_green_smoke_on_the_same_files_lets_the_task_start(folder: Path) -> None:
    """A passing receipt lets the task start, and a commit of the checked files keeps it valid."""
    project = Project.create(folder)
    project.gates(smoke=[PASSING])
    project.expect(0, "quality", "smoke")
    project.write("src/app.py", "print('checked')\n")
    assert smoke_status(project, "F01", 1) == "stale"
    project.expect(0, "quality", "smoke")
    project.git("commit", "-qam", "feat: muda o app")
    assert smoke_status(project, "F01", 0) == "green"


def check_the_task_in_progress_is_not_blocked(folder: Path) -> None:
    """Once a task is prepared, a red smoke does not stop it from being prepared again to fix it."""
    project = Project.create(folder)
    project.gates(smoke=[PASSING])
    project.expect(0, "quality", "smoke")
    project.expect(0, "prepare", "F01")
    project.gates(smoke=[FAILING])
    project.expect(1, "quality", "smoke")
    project.expect(0, "prepare", "F01", "--role", "reviewer")
