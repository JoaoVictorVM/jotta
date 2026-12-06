"""Case 029: the research phase. A lean spec in a project with code waits for a valid research file."""

from __future__ import annotations

from pathlib import Path

from harness_project import PASSING, Project

PRD = """# PRD

## Features

### F01: Task list

Users see their tasks.

### F02: Home screen

Users see a summary of their tasks.

## Dependency Graph

| # | Feature | Priority | Dependencies |
|---|---|---|---|
| F01 | Task list | 1 | None |
| F02 | Home screen | 2 | None |

## Execution Waves

- **Wave 1**: F01, F02
"""
RESEARCH = ".planning/research/F01-task-list.md"
VALID = """# Research: F01 Task list

## Files

- `src/app.py:1`: the entry point the list extends.

## Patterns

- Scripts print their result, as in `src/app.py:1`.

## Decisions

- There is no storage yet.
"""


def ready(folder: Path) -> Project:
    """A project with code, a low-risk PRD and a passing smoke."""
    project = Project.create(folder, PRD)
    project.gates(smoke=[PASSING])
    project.expect(0, "quality", "smoke")
    return project


def check_a_lean_spec_waits_for_the_research(folder: Path) -> None:
    """prepare --role spec-author refuses a lean spec while the research file is missing."""
    project = ready(folder)
    result = project.expect(1, "prepare", "F01", "--role", "spec-author").json()
    assert (result["status"], result["research"]["status"]) == ("blocked", "missing"), result
    assert result["research"]["path"] == RESEARCH, result
    assert "--role researcher" in result["research"]["instruction"], result


def check_the_research_is_verified_before_the_spec(folder: Path) -> None:
    """research check rejects a reference to lines that do not exist, and the spec starts once the file is valid."""
    project = ready(folder)
    packet = project.expect(0, "prepare", "F01", "--role", "researcher").json()["context_packet"]
    assert project.data(packet)["context_target"] == {"stage": "research", "tokens": 150000}
    project.write(RESEARCH, VALID.replace("`src/app.py:1`", "`src/app.py:4-9`"))
    errors = project.expect(1, "research", "check", "F01").json()["errors"]
    assert any("outside the file's 1 lines" in error for error in errors), errors
    project.write(RESEARCH, VALID)
    assert project.expect(0, "research", "check", "F01").json()["status"] == "present"
    result = project.expect(0, "prepare", "F01", "--role", "spec-author").json()
    assert result["research"]["status"] == "present", result


def check_research_off_skips_the_phase(folder: Path) -> None:
    """With planning.research set to off, a lean spec starts without research."""
    project = ready(folder)
    config = project.read(".jotta/config.yaml").replace("research: auto", "research: off")
    project.write(".jotta/config.yaml", config)
    result = project.expect(0, "prepare", "F01", "--role", "spec-author").json()
    assert result["research"]["status"] == "off", result
