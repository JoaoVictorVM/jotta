"""Case 037: Claude Code plugin mode. The plugin's hooks guard a project only after it hands Claude Code to them."""

from __future__ import annotations

import json
import shlex
from pathlib import Path

from harness_project import Project

PLUGIN_HOOKS = Path(__file__).resolve().parents[2] / "plugins" / "claude-code" / "hooks" / "hooks.json"
BLOCK, ALLOW = 2, 0
FORCE_PUSH = {"tool_name": "Bash", "tool_input": {"command": "git push --force origin main"}}


def plugin_command(event: str) -> list[str]:
    """The arguments after ``jotta`` that the committed plugin runs for ``event``."""
    hooks = json.loads(PLUGIN_HOOKS.read_text(encoding="utf-8"))["hooks"]
    command = shlex.split(hooks[event][0]["hooks"][0]["command"])
    assert command[0] == "jotta", command
    return command[1:]


def plugin_hook(project: Project, event: str, payload: dict[str, object]) -> tuple[int, str]:
    result = project.run(*plugin_command(event), stdin=json.dumps({"cwd": str(project.root), **payload}), root=False)
    return result.code, result.err


def jotta_hooks(project: Project) -> list[str]:
    settings = project.data(".claude/settings.json")
    return [
        hook["command"]
        for groups in (settings.get("hooks") or {}).values()
        for group in groups
        for hook in group["hooks"]
        if hook["command"].startswith("jotta hook")
    ]


def check_the_plugin_stays_quiet_in_project_mode(folder: Path) -> None:
    """Next to the project's own hooks, the plugin's hooks never answer, so no check runs twice."""
    project = Project.create(folder)
    assert len(jotta_hooks(project)) == 4
    assert plugin_hook(project, "PreToolUse", FORCE_PUSH) == (ALLOW, "")
    assert project.shell("git push --force origin main").code == BLOCK, "the project's hook still guards"


def check_plugin_mode_moves_the_guard_to_the_plugin(folder: Path) -> None:
    """After adapter claude --mode plugin, the project's hooks are gone and the plugin's hooks guard and gate."""
    project = Project.create(folder)
    result = project.expect(0, "adapter", "claude", "--mode", "plugin").json()
    assert ".claude/skills/prd-writer/SKILL.md" in result["removed"], result
    assert jotta_hooks(project) == []
    assert project.data(".claude/settings.json").get("permissions"), "the permission rules stay"
    code, message = plugin_hook(project, "PreToolUse", FORCE_PUSH)
    assert code == BLOCK and "force-push" in message, message
    project.gates(smoke=[])
    project.expect(0, "prepare", "F01")
    code, message = plugin_hook(project, "Stop", {"hook_event_name": "Stop", "stop_hook_active": False})
    assert code == BLOCK and "jotta quality" in message, message
    assert "Claude Code hooks not configured" not in project.run("doctor").out


def check_the_plugin_ignores_folders_without_a_harness(folder: Path) -> None:
    """A user-wide plugin never blocks anything in a folder that did not choose Jotta."""
    project = Project(folder / "plain")
    project.root.mkdir(parents=True)
    assert plugin_hook(project, "PreToolUse", FORCE_PUSH) == (ALLOW, "")
