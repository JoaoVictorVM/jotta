"""Case 021: Codex hooks. A patch to .env is denied, the shell cannot retry it, and the rest goes through."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from harness_project import Project


def patch(*files: tuple[str, str]) -> dict[str, Any]:
    body = "".join(f"*** {kind} File: {name}\n@@\n+API_KEY=\n" for kind, name in files)
    return {"tool_name": "apply_patch", "tool_input": {"command": f"*** Begin Patch\n{body}*** End Patch\n"}}


def decision(project: Project, payload: dict[str, Any]) -> str:
    result = project.hook("pre-tool-use", payload, "codex")
    assert result.code == 0, f"a Codex hook answers with exit code 0, got {result.code}: {result.err}"
    if not result.out.strip():
        return "allow"
    output = result.json().get("hookSpecificOutput", {})
    return str(output.get("permissionDecision", "allow"))


def check_a_patch_to_env_is_denied(folder: Path) -> None:
    """A patch that also updates .env gets a deny decision in the Codex protocol."""
    project = Project.create(folder)
    assert decision(project, patch(("Update", "src/app.py"), ("Update", ".env"))) == "deny"


def check_the_shell_cannot_retry_the_change(folder: Path) -> None:
    """The same change through the shell is denied too."""
    project = Project.create(folder)
    for command in ("echo API_KEY=x >> .env", "sed -i 's/a/b/' .env", "cat .env"):
        payload = {"tool_name": "Bash", "tool_input": {"command": command}}
        assert decision(project, payload) == "deny", command


def check_the_patch_without_the_secret_file_goes_through(folder: Path) -> None:
    """The code change and a new .env.example entry are allowed."""
    project = Project.create(folder)
    assert decision(project, patch(("Update", "src/app.py"), ("Add", ".env.example"))) == "allow"


def check_codex_runs_the_jotta_hooks(folder: Path) -> None:
    """.codex/hooks.json sends PreToolUse, PostToolUse and Stop to jotta in the Codex protocol."""
    project = Project.create(folder)
    hooks = project.data(".codex/hooks.json")["hooks"]
    commands = {
        event: [hook["command"] for entry in entries for hook in entry["hooks"]] for event, entries in hooks.items()
    }
    for event, name in (("PreToolUse", "pre-tool-use"), ("PostToolUse", "post-tool-use"), ("Stop", "stop")):
        assert f"jotta hook {name} --agent codex" in commands.get(event, []), event
