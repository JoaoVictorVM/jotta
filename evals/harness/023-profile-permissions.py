"""Case 023: profile permissions. In manual-classic the merge belongs to the user in every agent's settings."""

from __future__ import annotations

import fnmatch
import json
from pathlib import Path

from harness_project import Project


def claude(project: Project) -> dict[str, list[str]]:
    data = project.data(".claude/jotta-permissions.json")
    return {key: list(data[key]) for key in ("allow", "ask", "deny")}


def opencode_effect(project: Project, command: str) -> str:
    text = project.read(".opencode/opencode.jsonc")
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))
    rules = [rule for rule in json.loads(body)["permissions"] if rule["action"] == "shell"]
    matching = [rule for rule in rules if fnmatch.fnmatchcase(command, rule["resource"])]
    return str(matching[-1]["effect"]) if matching else "none"


def switch(project: Project, profile: str) -> None:
    for agent in ("claude", "codex", "opencode"):
        project.expect(0, "adapter", agent, "--profile", profile)


def check_manual_classic_denies_the_merge(folder: Path) -> None:
    """With manual-classic, Claude Code and OpenCode deny gh pr merge, and git commit only asks."""
    project = Project.create(folder)
    switch(project, "manual-classic")
    rules = claude(project)
    assert "Bash(gh pr merge *)" in rules["deny"], rules
    assert "Bash(git commit *)" in rules["ask"] and "Bash(git commit *)" not in rules["allow"], rules
    assert "Bash(gh pr merge *)" in project.data(".claude/settings.json")["permissions"]["deny"]
    assert opencode_effect(project, "gh pr merge 12 --merge") == "deny"


def check_lean_asks_before_the_merge(folder: Path) -> None:
    """With lean, the merge asks the user instead of being denied."""
    project = Project.create(folder)
    switch(project, "lean")
    rules = claude(project)
    assert "Bash(gh pr merge *)" in rules["ask"] and "Bash(gh pr merge *)" not in rules["deny"], rules
    assert opencode_effect(project, "gh pr merge 12 --merge") == "ask"


def check_the_rules_follow_the_configured_profile(folder: Path) -> None:
    """The adapters read execution_profile from .jotta/config.yaml when no profile is given."""
    project = Project.create(folder)
    config = project.read(".jotta/config.yaml").replace("execution_profile: lean", "execution_profile: manual-classic")
    project.write(".jotta/config.yaml", config)
    project.expect(0, "adapter", "claude")
    data = project.data(".claude/jotta-permissions.json")
    assert data["profile"] == "manual-classic" and "Bash(gh pr merge *)" in data["deny"], data
