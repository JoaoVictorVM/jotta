"""Case 001: dependency order. A feature cannot start before the features it depends on are complete."""

from __future__ import annotations

from pathlib import Path

from harness_project import Project


def check_a_feature_waits_for_its_dependencies(folder: Path) -> None:
    """F02 does not start before F01 is complete, and F03 does not start before F02."""
    project = Project.create(folder)
    blocked = project.expect(1, "prepare", "F02").json()
    assert blocked == {"status": "blocked", "missing_dependencies": ["F01"]}, blocked
    assert project.expect(1, "prepare", "F03").json()["missing_dependencies"] == ["F02"]
    project.expect(0, "prepare", "F01")
    project.expect(0, "checkpoint", "--status", "completed", "--evidence", "tests pass")
    project.expect(0, "prepare", "F02")
    assert project.expect(1, "prepare", "F03").json()["missing_dependencies"] == ["F02"]


def check_a_blocked_dependency_does_not_count_as_done(folder: Path) -> None:
    """A dependency checkpointed as blocked or failed still holds the next feature back."""
    project = Project.create(folder)
    project.expect(0, "prepare", "F01")
    project.expect(0, "checkpoint", "--status", "blocked", "--blocker", "waiting for the API")
    assert project.expect(1, "prepare", "F02").json()["missing_dependencies"] == ["F01"]
    project.expect(0, "checkpoint", "--task", "F01", "--status", "failed", "--blocker", "tests fail")
    assert project.expect(1, "prepare", "F02").json()["missing_dependencies"] == ["F01"]
