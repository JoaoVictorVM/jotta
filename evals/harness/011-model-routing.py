"""Case 011: model routing. Each task resolves its tier, and a missing model is inherited, never invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from harness_project import Project

TIERS = {
    "spec-writer": "efficient",
    "implement-feature": "balanced",
    "implement-feature-high-risk": "strong",
    "final-qa": "review",
}


def resolve(project: Project, task: str, *extra: str) -> dict[str, Any]:
    data: dict[str, Any] = project.expect(0, "models", "resolve", "--task", task, *extra).json()
    return data


def configure(project: Project, provider: str, **models: str | None) -> None:
    path = ".jotta/policy/routing.json"
    data = project.data(path)
    data["providers"][provider].update(models)
    project.write(path, json.dumps(data, indent=2))


def check_each_task_requests_its_tier(folder: Path) -> None:
    """The routing validates, and each task asks for the tier the policy gives it."""
    project = Project.create(folder)
    project.expect(0, "models", "validate")
    for task, tier in TIERS.items():
        assert resolve(project, task)["requested_tier"] == tier, task


def check_a_missing_model_is_inherited_without_a_false_switch(folder: Path) -> None:
    """With no model configured, the route inherits the platform model and names none."""
    project = Project.create(folder)
    route = resolve(project, "implement-feature")
    assert (route["status"], route["model"], route["source"]) == ("inherit", None, "platform-default"), route


def check_a_configured_model_resolves(folder: Path) -> None:
    """A provider model for the tier resolves, and a missing tier falls back to the next one."""
    project = Project.create(folder)
    configure(project, "anthropic", balanced="claude-sonnet-5-5", strong="claude-opus-5-5")
    route = resolve(project, "implement-feature", "--provider", "anthropic")
    assert (route["status"], route["model"], route["resolved_tier"]) == ("resolved", "claude-sonnet-5-5", "balanced")
    route = resolve(project, "spec-writer", "--provider", "anthropic")
    assert (route["status"], route["model"]) == ("resolved", "claude-sonnet-5-5"), route
    assert (route["requested_tier"], route["resolved_tier"]) == ("efficient", "balanced"), route


def check_the_context_packet_records_the_route(folder: Path) -> None:
    """A prepared task records its route: task, tier, effective model and decision source."""
    project = Project.create(folder)
    project.expect(0, "prepare", "F01", "--profile", "strict")
    run = project.state("current-run.json")
    route = project.data(run["context_packet"])["model_route"]
    assert route["task"] == "implement-feature-high-risk", route
    assert route["requested_tier"] == "strong", route
    assert (route["status"], route["model"], route["source"]) == ("inherit", None, "platform-default"), route
