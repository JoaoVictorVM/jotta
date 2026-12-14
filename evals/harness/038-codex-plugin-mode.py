"""Case 038: Codex plugin mode. The plugin's hooks guard a project only after it hands Codex to them."""

from __future__ import annotations

import json
import shlex
from pathlib import Path

from harness_project import Project

PLUGIN_HOOKS = Path(__file__).resolve().parents[2] / "plugins" / "codex" / "hooks" / "hooks.json"
FORCE_PUSH = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git push --force"}}


def plugin_hook(project: Project, event: str, payload: dict[str, object]) -> tuple[int, str]:
    """Run the command the committed Codex plugin runs for ``event``."""
    hooks = json.loads(PLUGIN_HOOKS.read_text(encoding="utf-8"))["hooks"]
    command = shlex.split(hooks[event][0]["hooks"][0]["command"])
    assert command[0] == "jotta", command
    result = project.run(*command[1:], stdin=json.dumps({"cwd": str(project.root), **payload}), root=False)
    return result.code, result.out


def denied(out: str) -> bool:
    return bool(out.strip()) and json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"


def check_the_plugin_stays_quiet_in_project_mode(folder: Path) -> None:
    """Next to the project's own Codex hooks, the plugin's hooks never answer."""
    project = Project.create(folder)
    assert plugin_hook(project, "PreToolUse", FORCE_PUSH) == (0, "")
    assert denied(project.shell("git push --force", agent="codex").out), "the project's hook still guards"


def check_plugin_mode_moves_the_guard_to_the_plugin(folder: Path) -> None:
    """After adapter codex --mode plugin, the plugin's hooks guard, and the rules and agents stay in .codex/."""
    project = Project.create(folder)
    result = project.expect(0, "adapter", "codex", "--mode", "plugin").json()
    assert ".agents/skills/prd-writer/SKILL.md" in result["removed"], result
    hooks = project.data(".codex/hooks.json").get("hooks") or {}
    assert not any("jotta hook" in json.dumps(groups) for groups in hooks.values()), hooks
    assert (project.root / ".codex" / "rules" / "jotta.rules").is_file()
    assert (project.root / ".codex" / "agents" / "reviewer.toml").is_file()
    code, out = plugin_hook(project, "PreToolUse", FORCE_PUSH)
    assert code == 0 and denied(out), out
    assert "Codex hooks not configured" not in project.run("doctor").out


def check_a_claude_plugin_project_does_not_wake_the_codex_plugin(folder: Path) -> None:
    """Each agent has its own mode: handing Claude Code to its plugin leaves the Codex plugin quiet."""
    project = Project.create(folder)
    project.expect(0, "adapter", "claude", "--mode", "plugin")
    assert plugin_hook(project, "PreToolUse", FORCE_PUSH) == (0, "")
