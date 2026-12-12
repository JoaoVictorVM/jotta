"""Case 036: maintainability gates. The stack suggests them, and strict can require them through gates.json."""

from __future__ import annotations

import json
from pathlib import Path

from harness_project import PASSING, PYTHON, Project

PRD = """# PRD

## Dependency Graph

| # | Feature | Priority | Dependencies |
|---|---|---|---|
| F01 | Home screen | 1 | None |
"""
BLOCK, ALLOW = 2, 0
# Passes once the file ``covered`` exists, standing in for a coverage threshold the agent has to reach.
COVERAGE = f"{PYTHON} -c \"import pathlib, sys; sys.exit(0 if pathlib.Path('covered').exists() else 1)\""


def require_maintainability(project: Project, *commands: str) -> None:
    path = ".jotta/sensors/computational/gates.json"
    data = project.data(path)
    data["profiles"].update(smoke=[PASSING], feature=[PASSING], maintainability=list(commands))
    data["completion"]["also_required"] = {"strict": ["maintainability"]}
    project.write(path, json.dumps(data, indent=2))


def check_the_stack_suggests_the_gates(folder: Path) -> None:
    """detect-stack --maintainability fills the profile with the coverage, mutation and architecture tools in use."""
    project = Project.create(folder, PRD)
    project.write(
        "pyproject.toml",
        "[project]\nname = 'app'\n[dependency-groups]\ndev = ['pytest', 'pytest-cov', 'mutmut']\n"
        "[tool.importlinter]\nroot_package = 'app'\n",
    )
    assert project.expect(0, "detect-stack").json().get("maintainability") is None
    result = project.expect(0, "detect-stack", "--maintainability").json()["maintainability"]
    assert [item["kind"] for item in result["gates"]] == ["coverage", "mutation", "architecture"], result
    profile = project.data(".jotta/sensors/computational/gates.json")["profiles"]["maintainability"]
    assert profile == [
        "python -m pytest -q --cov --cov-fail-under=80",
        "mutmut run",
        "lint-imports",
    ], profile


def check_strict_requires_the_gates_before_stopping(folder: Path) -> None:
    """With completion.also_required, a strict task stops only after the maintainability profile passes too."""
    project = Project.create(folder, PRD)
    require_maintainability(project, COVERAGE)
    project.expect(0, "quality", "smoke")
    project.expect(0, "prepare", "F01", "--profile", "strict")
    project.expect(0, "quality", "feature")
    refused = project.stop()
    assert refused.code == BLOCK and "jotta quality maintainability" in refused.err, refused
    project.expect(1, "quality", "maintainability")
    assert project.stop().code == BLOCK
    project.write("covered", "")
    project.expect(0, "quality", "maintainability")
    assert project.stop().code == ALLOW


def check_lean_is_not_held_by_strict_gates(folder: Path) -> None:
    """A lean task ignores the gates only strict requires, and doctor warns about a required profile left empty."""
    project = Project.create(folder, PRD)
    require_maintainability(project, COVERAGE)
    project.expect(0, "quality", "smoke")
    project.expect(0, "prepare", "F01", "--profile", "lean")
    project.expect(0, "quality", "smoke")
    assert project.stop().code == ALLOW
    require_maintainability(project)
    assert "strict requires the quality profile maintainability, which has no commands" in project.run("doctor").out
