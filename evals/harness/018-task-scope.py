"""Case 018: task edit scope. A strict task edits only the paths of its spec, and only a person widens them."""

from __future__ import annotations

from pathlib import Path

from harness_project import Project

PRD = """# PRD

## Dependency Graph

| # | Feature | Priority | Dependencies |
|---|---|---|---|
| F01 | Home screen | 1 | None |
"""
SPEC = """# Spec: Home screen

| File Path | New/Modified | Purpose | Key Responsibilities |
|---|---|---|---|
| `src/home.py` | New | Screen | Render |
| `tests/` | New | Tests | Cover the screen |
"""
BLOCK, ALLOW = 2, 0


def scoped(folder: Path, profile: str) -> Project:
    project = Project.create(folder, PRD)
    project.write(".planning/features/F01-home-screen/spec.md", SPEC)
    project.expect(0, "prepare", "F01", "--profile", profile)
    return project


def check_strict_blocks_edits_outside_the_spec(folder: Path) -> None:
    """The spec's files and .planning/ are editable; src/payments.py is blocked with the command a person runs."""
    project = scoped(folder, "strict")
    assert project.edit("src/home.py").code == ALLOW
    assert project.edit(str(project.root / "tests" / "test_home.py"), "Write").code == ALLOW
    assert project.edit(".planning/features/F01-home-screen/progress.md").code == ALLOW
    blocked = project.edit("src/payments.py")
    assert blocked.code == BLOCK, blocked
    assert "src/payments.py" in blocked.err and "jotta scope allow" in blocked.err, blocked.err


def check_the_agent_cannot_widen_its_own_scope(folder: Path) -> None:
    """The agent can neither run jotta scope allow nor edit the context packet that records the scope."""
    project = scoped(folder, "strict")
    assert project.shell("jotta scope allow src/payments.py --reason needed").code == BLOCK
    packet = project.state("current-run.json")["context_packet"]
    assert project.edit(packet).code == BLOCK, packet


def check_a_person_widens_the_scope(folder: Path) -> None:
    """After a person runs jotta scope allow, the edit goes through and the packet records why."""
    project = scoped(folder, "strict")
    project.expect(0, "scope", "allow", "src/payments.py", "--reason", "shared price helper")
    assert project.edit("src/payments.py").code == ALLOW
    run = project.state("current-run.json")
    additions = project.data(run["context_packet"])["scope_additions"]
    assert [(item["paths"], item["reason"]) for item in additions] == [(["src/payments.py"], "shared price helper")]


def check_lean_only_warns(folder: Path) -> None:
    """In lean, an edit outside the scope goes through with a warning for the user."""
    project = scoped(folder, "lean")
    warned = project.edit("src/payments.py")
    assert warned.code == ALLOW, warned
    assert "src/payments.py" in warned.out, warned.out
