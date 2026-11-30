"""Case 010: budget guard. Warning, human gate, scoped authorization, reservations and the hard stop."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from harness_project import Project

CONTINUE, WARNING, HUMAN_GATE, HARD_STOP = 0, 0, 2, 3


def check(project: Project, code: int, scope: str = "feature") -> dict[str, Any]:
    result = project.run("budget", "check", "--scope", scope)
    data: dict[str, Any] = result.json()
    assert result.code == code, (
        f"at {data.get('effective_percent')}% the {scope} check exited with {result.code}: {data}"
    )
    return data


def spend(project: Project, dollars: float) -> None:
    project.expect(0, "budget", "record", "--estimated-cost-usd", str(dollars))


def check_the_thresholds_warn_gate_and_stop(folder: Path) -> None:
    """Below 70% continues, 70% warns, 85% stops at the human gate and 95% is a hard stop."""
    project = Project.create(folder)
    assert check(project, CONTINUE)["status"] == "continue"
    spend(project, 14)
    assert check(project, WARNING)["status"] == "warning"
    spend(project, 3)
    assert check(project, HUMAN_GATE)["status"] == "human-gate"
    spend(project, 2)
    assert check(project, HARD_STOP)["status"] == "hard-stop"


def check_an_authorization_covers_only_its_scope_and_never_the_hard_stop(folder: Path) -> None:
    """A feature authorization up to 90% lets the feature continue, not the wave, and never passes 95%."""
    project = Project.create(folder)
    spend(project, 17)
    project.expect(0, "budget", "authorize", "--scope", "feature", "--until-percent", "90", "--reason", "finish F01")
    check(project, CONTINUE, "feature")
    check(project, HUMAN_GATE, "wave")
    spend(project, 2)
    check(project, HARD_STOP, "feature")


def check_reservations_count_before_dispatch(folder: Path) -> None:
    """A reservation for parallel agents counts toward the percentage until it is released."""
    project = Project.create(folder)
    spend(project, 10)
    check(project, CONTINUE)
    project.expect(0, "budget", "reserve", "--id", "workers", "--scope", "wave", "--estimated-cost-usd", "7")
    assert check(project, HUMAN_GATE)["status"] == "human-gate"
    project.expect(0, "budget", "release", "--id", "workers")
    assert check(project, CONTINUE)["status"] == "continue"
    usage = project.state("usage.json")
    assert usage["reservations"] == [], usage["reservations"]


def check_unavailable_provider_usage_falls_back_to_the_local_budget(folder: Path) -> None:
    """Without the provider's percentage, the guard uses the local budget and does not claim a provider figure."""
    project = Project.create(folder)
    project.expect(0, "budget", "record", "--provider-usage-unavailable")
    spend(project, 17)
    data = check(project, HUMAN_GATE)
    assert (data["effective_source"], data["effective_percent"]) == ("execution", 85.0), data
    assert (data["provider_usage_percent"], data["provider_usage_source"]) == (None, "unavailable"), data
