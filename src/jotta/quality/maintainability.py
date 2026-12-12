"""Suggest the optional maintainability gates: minimum coverage, mutation testing and architecture rules.

The suggestion reads the same root files as the stack detection and offers a command only for a tool the project
already uses:

| Stack | Coverage | Mutation testing | Architecture rules |
|---|---|---|---|
| Python | ``pytest-cov``, or ``coverage`` | ``mutmut`` | ``import-linter`` with its contracts |
| Node | a ``coverage`` script, or Vitest or Jest | Stryker | dependency-cruiser with its config |

``jotta detect-stack --maintainability`` writes the commands to the ``maintainability`` profile of ``gates.json``
when that profile is empty or still equal to the previous suggestion. The profile runs only when something asks for
it: ``jotta quality maintainability``, or a run profile that lists it under ``completion.also_required``, which the
``Stop`` hook then enforces next to the regular profile.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, load_json, write_json_atomic
from jotta.quality.detect import detect_node, node_manager, python_manager, read, uses

PROFILE = "maintainability"
DEFAULT_COVERAGE = 80
DEPCRUISE_CONFIGS = (".dependency-cruiser.js", ".dependency-cruiser.cjs", ".dependency-cruiser.json")
VITEST_COVERAGE = re.compile(r"^@vitest/coverage-")


def coverage_minimum(gates: JSONDict) -> int:
    value = (gates.get(PROFILE) or {}).get("coverage_min", DEFAULT_COVERAGE)
    return int(value) if isinstance(value, int) and not isinstance(value, bool) else DEFAULT_COVERAGE


def gate(kind: str, tool: str, command: str, evidence: str) -> JSONDict:
    return {"kind": kind, "tool": tool, "command": command, "evidence": evidence}


def python_gates(root: Path, minimum: int) -> list[JSONDict]:
    manifests = [root / name for name in ("pyproject.toml", "setup.cfg")]
    text = "\n".join(read(path) for path in [*manifests, *root.glob("requirements*.txt")])
    if not text.strip() and not (root / "setup.py").is_file():
        return []
    prefix = {"uv": "uv run ", "poetry": "poetry run ", "pip": "python -m "}[python_manager(root, read(manifests[0]))]
    runner = prefix if prefix != "python -m " else ""
    found = []
    if uses("pytest-cov", text):
        command = f"{prefix}pytest -q --cov --cov-fail-under={minimum}"
        found.append(gate("coverage", "pytest-cov", command, "pytest-cov"))
    elif uses("coverage", text, root / ".coveragerc"):
        command = f"{prefix}coverage run -m pytest -q && {prefix}coverage report --fail-under={minimum}"
        found.append(gate("coverage", "coverage", command, "coverage"))
    if uses("mutmut", text, root / "mutmut_config.py"):
        found.append(gate("mutation", "mutmut", f"{runner}mutmut run", "mutmut"))
    if (root / ".importlinter").is_file() or "[tool.importlinter" in text or "[importlinter" in text:
        found.append(gate("architecture", "import-linter", f"{runner}lint-imports", "import-linter contracts"))
    return found


def node_gates(root: Path) -> list[JSONDict]:
    if detect_node(root) is None:
        return []
    try:
        package = json.loads(read(root / "package.json"))
    except json.JSONDecodeError:
        package = {}
    if not isinstance(package, dict):
        package = {}
    manager = node_manager(root, package)
    execute = {"npm": "npx", "pnpm": "pnpm exec", "yarn": "yarn"}[manager]
    raw_scripts = package.get("scripts")
    scripts: JSONDict = raw_scripts if isinstance(raw_scripts, dict) else {}
    dependencies = {
        name
        for key in ("dependencies", "devDependencies")
        if isinstance(package.get(key), dict)
        for name in package[key]
    }
    found = []
    if "coverage" in scripts:
        command = "yarn coverage" if manager == "yarn" else f"{manager} run coverage"
        found.append(gate("coverage", "coverage script", command, "package.json scripts"))
    elif "vitest" in dependencies and any(VITEST_COVERAGE.match(name) for name in dependencies):
        found.append(gate("coverage", "vitest", f"{execute} vitest run --coverage", "vitest"))
    elif "jest" in dependencies:
        found.append(gate("coverage", "jest", f"{execute} jest --coverage", "jest"))
    if "@stryker-mutator/core" in dependencies:
        found.append(gate("mutation", "stryker", f"{execute} stryker run", "@stryker-mutator/core"))
    config = next((name for name in DEPCRUISE_CONFIGS if (root / name).is_file()), None)
    if "dependency-cruiser" in dependencies and config:
        command = f"{execute} depcruise --config {config} ."
        found.append(gate("architecture", "dependency-cruiser", command, config))
    return found


def suggest(root: Path, minimum: int = DEFAULT_COVERAGE) -> list[JSONDict]:
    """The maintainability gates the project's tools allow, Python first, then Node."""
    return [*python_gates(root, minimum), *node_gates(root)]


def plan(paths: ProjectPaths) -> JSONDict:
    """What ``--maintainability`` would write: the suggested gates and whether the profile is free to fill."""
    gates = load_json(paths.gates, {})
    suggested = suggest(paths.root, coverage_minimum(gates))
    commands = [item["command"] for item in suggested]
    current = (gates.get("profiles") or {}).get(PROFILE) or []
    previous = ((gates.get("detected") or {}).get(PROFILE)) or []
    if not commands or current == commands:
        status = "unchanged"
    elif not current or current == previous:
        status = "filled"
    else:
        status = "kept"
    return {"status": status, "gates": suggested, "commands": commands}


def apply(paths: ProjectPaths, result: JSONDict) -> None:
    """Write the suggested commands to the profile when it is free, and record the suggestion."""
    if not result["commands"]:
        return
    gates = load_json(paths.gates, {})
    if result["status"] == "filled":
        gates["profiles"] = {**(gates.get("profiles") or {}), PROFILE: result["commands"]}
    gates["detected"] = {**(gates.get("detected") or {}), PROFILE: result["commands"]}
    write_json_atomic(paths.gates, gates)


def also_required(gates: JSONDict) -> dict[str, list[str]]:
    """The extra quality profiles each run profile must pass, from ``completion.also_required``."""
    configured = (gates.get("completion") or {}).get("also_required") or {}
    if not isinstance(configured, dict):
        return {}
    return {
        str(profile): [str(name) for name in names]
        for profile, names in configured.items()
        if isinstance(names, list) and names
    }


def doctor_warnings(paths: ProjectPaths) -> list[str]:
    """A run profile that requires a quality profile which does not exist or has no commands."""
    gates = load_json(paths.gates, {})
    profiles = gates.get("profiles") or {}
    warnings = []
    for run_profile, names in sorted(also_required(gates).items()):
        for name in names:
            if name not in profiles:
                warnings.append(f"{run_profile} requires the quality profile {name}, which gates.json does not define")
            elif not profiles[name]:
                hint = "; run `jotta detect-stack --maintainability`" if name == PROFILE else ""
                warnings.append(f"{run_profile} requires the quality profile {name}, which has no commands{hint}")
    return warnings
