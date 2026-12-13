"""Generate the Claude Code configuration of a project from its harness files.

The adapter writes these files under ``.claude/``:

- ``settings.json`` gets the ``jotta hook`` commands and the ``Bash`` permission rules of the active execution
  profile, merged into any existing settings without removing or duplicating the user's entries;
- ``jotta-permissions.json`` records the permission rules the adapter added, so a profile change replaces them;
- ``agents/<name>.md`` gets one subagent per role in ``.jotta/agents/``, with read-only tools for the reviewers;
- ``skills/<name>/SKILL.md`` gets one entry per skill in ``.jotta/skills/``, pointing back to the canonical file so
  its references keep resolving and there is only one copy to maintain.

With ``adapters.claude: plugin`` in ``config.yaml`` the Jotta plugin for Claude Code provides the hooks, agents and
skills, so the adapter writes only the permission rules, takes the Jotta hooks out of ``settings.json`` and deletes the
agents and skills it generated before. The plugin's hooks run ``jotta hook <event> --plugin``, which answers only in a
project in plugin mode, so a hook never runs twice.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from jotta.adapters.common import (
    SESSION_TIMEOUT,
    AdapterPlan,
    HookSpec,
    SettingsError,
    apply_adapter,
    first_paragraph,
    frontmatter,
    is_generated,
    marker,
    merge_hooks,
    missing_hook_events,
    render_json,
    split_frontmatter,
    stage,
    stage_hooks,
    stage_removal,
    stage_skills,
)
from jotta.adapters.permissions import EFFECTS, ShellRules, shell_rules
from jotta.core.config import section
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict

Rules = dict[str, list[str]]

__all__ = [
    "apply_adapter",
    "first_paragraph",
    "merge_settings",
    "missing_hooks",
    "mode",
    "plan_adapter",
    "set_mode",
    "split_frontmatter",
]

HOOKS: HookSpec = {
    "PreToolUse": {
        "matcher": "Bash|Read|Edit|MultiEdit|Write|NotebookEdit|Grep|Glob",
        "command": "jotta hook pre-tool-use",
    },
    "PostToolUse": {"matcher": "Edit|MultiEdit|Write|NotebookEdit", "command": "jotta hook post-tool-use"},
    "Stop": {"matcher": None, "command": "jotta hook stop"},
    "SessionStart": {"matcher": "startup|clear", "command": "jotta hook session-start", "timeout": SESSION_TIMEOUT},
}
PLUGIN_FLAG = "--plugin"
PLUGIN_HOOKS: HookSpec = {
    event: {**entry, "command": f"{entry['command']} {PLUGIN_FLAG}"} for event, entry in HOOKS.items()
}
MODES = ("project", "plugin")
READ_ONLY_TOOLS = "Read, Grep, Glob"
AGENT_TOOLS = {
    "reviewer": READ_ONLY_TOOLS,
    "qa-reviewer": READ_ONLY_TOOLS,
    "researcher": "Read, Grep, Glob, Write, Edit",
    "spec-author": "Read, Grep, Glob, Write, Edit",
}


def claude_dir(paths: ProjectPaths) -> Path:
    return paths.root / ".claude"


def mode(paths: ProjectPaths) -> str:
    """``plugin`` when ``adapters.claude`` in ``config.yaml`` hands the hooks, agents and skills to the plugin."""
    return "plugin" if section(paths, "adapters").get("claude") == "plugin" else "project"


def set_mode(paths: ProjectPaths, value: str) -> None:
    """Write ``adapters.claude: <value>`` to ``config.yaml``, adding the section when it is missing."""
    if value not in MODES:
        raise ValueError(f"unknown Claude Code adapter mode: {value}")
    config = paths.harness / "config.yaml"
    lines = config.read_text(encoding="utf-8").splitlines()
    start = next((index for index, line in enumerate(lines) if re.match(r"^adapters:\s*(#.*)?$", line)), None)
    if start is None:
        lines += ["", "adapters:", f"  claude: {value}"]
    else:
        end = next(
            (index for index in range(start + 1, len(lines)) if lines[index].strip() and not lines[index][0].isspace()),
            len(lines),
        )
        found = next((index for index in range(start + 1, end) if re.match(r"^\s+claude:", lines[index])), None)
        if found is None:
            lines.insert(start + 1, f"  claude: {value}")
        else:
            lines[found] = re.sub(r"^(\s+claude:\s*)[^\s#]*", lambda match: match.group(1) + value, lines[found])
    config.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def merge_settings(current: JSONDict) -> JSONDict:
    """Add the Jotta hooks to ``current`` settings, keeping every existing key and hook."""
    return merge_hooks(current, HOOKS)


def agent_file(source: Path, paths: ProjectPaths) -> str:
    """A Claude Code subagent built from a harness role."""
    name = source.stem
    body = source.read_text(encoding="utf-8")
    header = frontmatter({"name": name, "description": first_paragraph(body), "tools": AGENT_TOOLS.get(name, "")})
    return f"{header}\n\n<!-- {marker(paths.relative(source), 'claude')} -->\n\n{body}"


def claude_rules(shell: ShellRules) -> Rules:
    return {effect: [f"Bash({pattern})" for pattern in patterns] for effect, patterns in shell.by_effect().items()}


def read_record(path: Path) -> Rules:
    """The permission rules a previous run added, or none when the record is missing or unreadable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {effect: [str(item) for item in data.get(effect) or [] if isinstance(item, str)] for effect in EFFECTS}


def merge_permissions(current: JSONDict, previous: Rules, rules: Rules) -> JSONDict:
    """Replace the rules a previous run added with ``rules``, keeping every rule of the user."""
    permissions = current.get("permissions", {})
    if not isinstance(permissions, dict):
        raise SettingsError("`permissions` is not an object")
    permissions = dict(permissions)
    for effect in EFFECTS:
        existing = permissions.get(effect, [])
        if not isinstance(existing, list):
            raise SettingsError(f"`permissions.{effect}` is not a list")
        kept = [item for item in existing if item not in previous.get(effect, [])]
        merged = kept + [item for item in rules[effect] if item not in kept]
        if merged:
            permissions[effect] = merged
        else:
            permissions.pop(effect, None)
    result = dict(current)
    if permissions:
        result["permissions"] = permissions
    else:
        result.pop("permissions", None)
    return result


def record_file(paths: ProjectPaths, shell: ShellRules, rules: Rules) -> str:
    origin = paths.relative(paths.policy / "profile-permissions.json")
    return render_json({"generated": marker(origin, "claude"), "profile": shell.profile, **rules})


def plan_adapter(paths: ProjectPaths, profile: str | None = None, adapter_mode: str | None = None) -> AdapterPlan:
    """Compute the Claude Code configuration of a project without touching the disk.

    ``adapter_mode`` overrides the mode in ``config.yaml``.
    """
    plugin = (adapter_mode or mode(paths)) == "plugin"
    plan = AdapterPlan(root=paths.root)
    target = claude_dir(paths)
    try:
        shell = shell_rules(paths, profile)
    except (OSError, ValueError) as exc:
        plan.error = f"cannot read the profile permissions: {exc}"
        return plan
    record = target / "jotta-permissions.json"
    rules = claude_rules(shell)
    previous = read_record(record) if is_generated(record) else {}
    stage_hooks(
        plan,
        target / "settings.json",
        HOOKS,
        paths,
        extra=lambda settings: merge_permissions(settings, previous, rules),
        remove=plugin,
    )
    if plan.error:
        return plan
    stage(plan, record, record_file(paths, shell, rules))
    if plugin:
        for path in sorted([*(target / "agents").glob("*.md"), *(target / "skills").glob("*/SKILL.md")]):
            stage_removal(plan, path)
        return plan
    for source in sorted((paths.harness / "agents").glob("*.md")):
        stage(plan, target / "agents" / source.name, agent_file(source, paths))
    stage_skills(plan, paths, target / "skills", "claude")
    return plan


def missing_hooks(paths: ProjectPaths) -> list[str]:
    """The Jotta hook events missing from the project's Claude Code settings; none when the plugin provides them."""
    if mode(paths) == "plugin":
        return []
    return missing_hook_events(claude_dir(paths) / "settings.json", HOOKS)
