"""Check the integrity of an installed harness."""

from __future__ import annotations

import json
import re

from jotta.adapters import claude, codex, opencode, permissions
from jotta.commands import adapter
from jotta.core.context import profile_token_estimates
from jotta.core.paths import ProjectPaths
from jotta.core.state import load_json
from jotta.hooks import policy
from jotta.isolation import devcontainer, orca
from jotta.quality import detect, maintainability
from jotta.routing import router

SKILL_REFERENCE = re.compile(r"\]\((references/[^)]+)\)")


def profile_permission_errors(paths: ProjectPaths) -> list[str]:
    """Problems in the profile permissions file and the configured execution profile."""
    errors = []
    profile = permissions.active_profile(paths)
    if profile not in permissions.PROFILES:
        errors.append(f"unknown execution profile in config.yaml: {profile}")
    source = permissions.source(paths)
    if source.is_file():
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return [*errors, f"profile permissions unreadable: {exc}"]
        errors.extend(f"profile permissions: {error}" for error in permissions.validate(data))
    return errors


def run(paths: ProjectPaths) -> int:
    errors: list[str] = []
    warnings: list[str] = []
    for path in paths.required():
        if not path.exists():
            errors.append(f"absent: {path.relative_to(paths.root)}")
    json_files = (
        paths.tasks,
        paths.run,
        paths.usage,
        paths.routing,
        paths.budget_policy,
        paths.budget_providers,
        paths.gates,
    )
    for path in json_files:
        if path.exists():
            try:
                load_json(path)
            except (OSError, json.JSONDecodeError) as exc:
                errors.append(f"invalid JSON {path.relative_to(paths.root)}: {exc}")
    for skill in paths.skills.glob("*/SKILL.md"):
        text = skill.read_text(encoding="utf-8")
        if not text.startswith("---\n") or "\nname:" not in text or "\ndescription:" not in text:
            errors.append(f"invalid skill frontmatter: {skill.relative_to(paths.root)}")
        for reference in SKILL_REFERENCE.findall(text):
            if not (skill.parent / reference).exists():
                errors.append(f"broken skill reference: {skill.parent.relative_to(paths.root)}/{reference}")
    try:
        routing_data = router.load(paths.routing)
        errors.extend(f"model routing: {error}" for error in router.validate(routing_data))
        warnings.extend(f"model routing: {warning}" for warning in router.warnings(routing_data))
    except (OSError, ValueError, KeyError) as exc:
        errors.append(f"model routing unavailable: {exc}")
    warnings.extend(detect.doctor_warnings(paths))
    warnings.extend(maintainability.doctor_warnings(paths))
    warnings.extend(policy.doctor_warnings(paths))
    warnings.extend(devcontainer.doctor_warnings(paths))
    errors.extend(profile_permission_errors(paths))
    missing_hooks = claude.missing_hooks(paths)
    if missing_hooks:
        warnings.append(f"Claude Code hooks not configured ({', '.join(missing_hooks)}); run `jotta adapter claude`")
    missing_codex = codex.missing_hooks(paths)
    if missing_codex:
        warnings.append(f"Codex hooks not configured ({', '.join(missing_codex)}); run `jotta adapter codex`")
    missing_opencode = opencode.missing_config(paths)
    if missing_opencode:
        warnings.append("OpenCode permission rules not generated; run `jotta adapter opencode`")
    reported = {"claude": bool(missing_hooks), "codex": bool(missing_codex), "opencode": missing_opencode}
    for agent in adapter.outdated(paths):
        if not reported[agent]:
            warnings.append(
                f"{agent} configuration is out of date with the harness or the profile; run `jotta adapter {agent}`"
            )
    if not orca.available():
        warnings.append("Orca CLI unavailable in this shell; autonomous GitHub worktree launch will stop")
    print("DOCTOR FAILED" if errors else "DOCTOR OK")
    for error in errors:
        print(f"- {error}")
    for warning in warnings:
        print(f"- WARNING: {warning}")
    estimates = profile_token_estimates(paths.skills)
    print(f"- static skill estimate lean: {estimates.get('lean', 0)} tokens")
    print(f"- static skill estimate strict: {estimates.get('strict', 0)} tokens")
    return 1 if errors else 0
