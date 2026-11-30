"""Case 022: OpenCode permissions. Every spelling of a force push is denied, in OpenCode and in the hooks."""

from __future__ import annotations

import fnmatch
import json
from pathlib import Path
from typing import Any

from harness_project import Project

FORCE_PUSHES = (
    "git push --force",
    "git push --force origin feat/login",
    "git push -f origin feat/login",
    "git push origin +feat/login",
    "git push --force-with-lease origin feat/login",
    "git push origin :feat/login",
)


def rules(project: Project) -> list[dict[str, Any]]:
    text = project.read(".opencode/opencode.jsonc")
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))
    data: list[dict[str, Any]] = json.loads(body)["permissions"]
    return data


def effect(project: Project, command: str) -> str:
    """The effect of the last shell rule that matches ``command``, as OpenCode applies them."""
    matching = [
        rule for rule in rules(project) if rule["action"] == "shell" and fnmatch.fnmatchcase(command, rule["resource"])
    ]
    assert matching, f"no OpenCode rule matches {command!r}"
    return str(matching[-1]["effect"])


def check_opencode_denies_every_force_push(folder: Path) -> None:
    """The generated opencode.jsonc denies each spelling of a force push or a remote deletion."""
    project = Project.create(folder)
    for command in FORCE_PUSHES:
        assert effect(project, command) == "deny", command
    assert effect(project, "git push origin feat/login") == "ask"


def check_the_hooks_deny_them_for_the_other_agents(folder: Path) -> None:
    """The Claude Code and Codex hooks block the same pushes, so no agent can retry with another spelling."""
    project = Project.create(folder)
    for command in FORCE_PUSHES:
        assert project.shell(command).code == 2, command
        answer = project.shell(command, "codex").json()
        assert answer["hookSpecificOutput"]["permissionDecision"] == "deny", command
