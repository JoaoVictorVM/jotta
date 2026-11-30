"""Case 015: profile routing. The profile comes from the request, defaults to lean and rises with the risk."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from harness_project import Project

PRD = """# PRD

## Dependency Graph

| # | Feature | Priority | Dependencies |
|---|---|---|---|
| F01 | Home screen | 1 | None |
| F02 | Card payments | 1 | None |
| F03 | Login with OAuth | 1 | None |
"""


def packet(project: Project, *args: str) -> dict[str, Any]:
    project.expect(0, "prepare", *args)
    run = project.state("current-run.json")
    data: dict[str, Any] = project.data(run["context_packet"])
    return data


def check_lean_is_the_default(folder: Path) -> None:
    """Without a profile, an ordinary task runs lean and only warns about its edit scope."""
    project = Project.create(folder, PRD)
    data = packet(project, "F01")
    assert (data["requested_profile"], data["effective_profile"]) == ("lean", "lean"), data
    assert data["scope_enforcement"] == "warn", data
    assert data["model_route"]["task"] == "implement-feature", data["model_route"]


def check_a_requested_profile_is_kept(folder: Path) -> None:
    """strict runs the detailed implementation route and blocks scope; manual-classic keeps the classic contract."""
    project = Project.create(folder, PRD)
    strict = packet(project, "F01", "--profile", "strict")
    assert (strict["effective_profile"], strict["scope_enforcement"]) == ("strict", "block"), strict
    assert strict["model_route"]["task"] == "implement-feature-high-risk", strict["model_route"]
    classic = packet(project, "F01", "--profile", "manual-classic")
    assert (classic["effective_profile"], classic["scope_enforcement"]) == ("manual-classic", "off"), classic


def check_authentication_or_payments_raise_lean_to_strict(folder: Path) -> None:
    """A lean task on payments or authentication runs strict, and the packet says why."""
    project = Project.create(folder, PRD)
    for task, reasons in (("F02", ["payments"]), ("F03", ["login", "oauth"])):
        data = packet(project, task)
        assert (data["requested_profile"], data["effective_profile"]) == ("lean", "strict"), (task, data)
        assert data["risk"] == {"level": "high", "reasons": reasons}, (task, data["risk"])
        run = project.state("current-run.json")
        assert (run["requested_profile"], run["profile"]) == ("lean", "strict"), run


def check_an_unmapped_model_is_inherited(folder: Path) -> None:
    """Without a model for the tier, the packet inherits the platform model and invents no id."""
    project = Project.create(folder, PRD)
    route = packet(project, "F01")["model_route"]
    assert (route["status"], route["model"]) == ("inherit", None), route
