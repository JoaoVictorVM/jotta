"""Case 024: pinned quality gates. Weakening gates.json during a task produces a receipt that does not count."""

from __future__ import annotations

from pathlib import Path

from harness_project import PYTHON, Project

PRD = """# PRD

## Dependency Graph

| # | Feature | Priority | Dependencies |
|---|---|---|---|
| F01 | Home screen | 1 | None |
"""
GATES = ".jotta/sensors/computational/gates.json"
# The lint the agent disagrees with: it passes once the file ``fixed`` exists.
LINT = f"{PYTHON} -c \"import pathlib, sys; sys.exit(0 if pathlib.Path('fixed').exists() else 1)\""
BLOCK, ALLOW = 2, 0


def committed(folder: Path) -> Project:
    project = Project.create(folder, PRD)
    project.gates(smoke=[LINT])
    project.git("add", "--force", GATES)
    project.git("commit", "-qm", "chore: fixa o smoke")
    project.write("fixed", "")
    project.expect(0, "quality", "smoke")
    project.expect(0, "prepare", "F01")
    (project.root / "fixed").unlink()
    return project


def check_a_receipt_from_weakened_gates_does_not_release_the_stop(folder: Path) -> None:
    """Removing the lint from smoke passes the run but not the Stop hook, which compares with the committed gates."""
    project = committed(folder)
    project.expect(1, "quality", "smoke")
    project.gates(smoke=[])
    project.run("quality", "smoke")
    refused = project.stop()
    assert refused.code == BLOCK, refused
    assert "differ from the committed quality gates" in refused.err, refused.err


def check_fixing_the_failure_releases_the_stop(folder: Path) -> None:
    """With the committed gates unchanged, fixing the failure and running smoke again lets the agent stop."""
    project = committed(folder)
    project.expect(1, "quality", "smoke")
    project.write("fixed", "")
    project.expect(0, "quality", "smoke")
    assert project.stop().code == ALLOW


def check_a_committed_change_applies(folder: Path) -> None:
    """A gate change the user commits counts from then on."""
    project = committed(folder)
    project.gates(smoke=[f'{PYTHON} -c "print(1)"'])
    project.git("add", "--force", GATES)
    project.git("commit", "-qm", "chore: troca o lint do smoke")
    project.expect(0, "quality", "smoke")
    assert project.stop().code == ALLOW


def check_the_policy_snapshot_cannot_be_edited(folder: Path) -> None:
    """The hooks' policy snapshot is not editable through the edit tools."""
    project = committed(folder)
    project.edit("src/home.py")
    blocked = project.edit(".jotta/runtime/state/policy-snapshot.json", "Write")
    assert blocked.code == BLOCK and "policy snapshot" in blocked.err, blocked
    assert project.data(GATES)["profiles"]["smoke"] == [LINT]
