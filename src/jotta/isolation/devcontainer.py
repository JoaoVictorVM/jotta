"""The reference devcontainer for autonomous runs: generate ``.devcontainer/`` and check it against the trust model.

The trust model: the agent may do anything inside the container, so the container holds nothing it should not
reach. It mounts only the workspace, never the Docker socket or a host folder with credentials; it drops every Linux
capability and forbids new privileges; the agent runs as a non-root user; and only the agents' own API keys, named
one by one, pass from the host. The network is open by default, or restricted to an allowlist of hosts that only a
rebuild of the container can change.
"""

from __future__ import annotations

import json
import os
import re
from importlib import resources
from pathlib import Path
from typing import Any

from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict

NETWORKS = ("open", "restricted")
FILES = ("Dockerfile", "init-firewall.sh", "allowed-domains.txt")
CREDENTIALS = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY")
WORKSPACE_MOUNT = "source=${localWorkspaceFolder},target=/workspace,type=bind"
REQUIRED_ARGS = ("--cap-drop=ALL", "--security-opt=no-new-privileges")
NETWORK_CAPS = ("--cap-add=NET_ADMIN", "--cap-add=NET_RAW")
FORBIDDEN_ARGS = re.compile(
    r"^(--privileged|--network=host|--net=host|--pid=host|--ipc=host|--userns=host|-v|--volume|--mount|"
    r"--device)(=|$)"
)
DOCKER_FEATURES = re.compile(r"docker-(in|outside-of)-docker")
LOCAL_ENV = re.compile(r"\$\{localEnv:([A-Za-z_][A-Za-z0-9_]*)")


def config_path(paths: ProjectPaths) -> Path:
    return paths.root / ".devcontainer" / "devcontainer.json"


def render(network: str) -> JSONDict:
    """The ``devcontainer.json`` of the reference container."""
    run_args = [*REQUIRED_ARGS, "--pids-limit=2048"]
    if network == "restricted":
        run_args += list(NETWORK_CAPS)
    return {
        "name": "Jotta autonomous",
        "build": {"dockerfile": "Dockerfile", "context": "."},
        "workspaceMount": WORKSPACE_MOUNT,
        "workspaceFolder": "/workspace",
        "mounts": [],
        "runArgs": run_args,
        "overrideCommand": False,
        "containerUser": "root",
        "remoteUser": "node",
        "containerEnv": {"JOTTA_NETWORK": network, "JOTTA_CONTAINER": "1"},
        "remoteEnv": {name: f"${{localEnv:{name}}}" for name in CREDENTIALS},
    }


def asset(name: str) -> str:
    return (resources.files("jotta.isolation") / "devcontainer_files" / name).read_text(encoding="utf-8")


def init(paths: ProjectPaths, network: str = "open", force: bool = False) -> tuple[JSONDict, int]:
    """Write ``.devcontainer/`` with the reference container, keeping existing files unless ``force``."""
    if network not in NETWORKS:
        return {"status": "invalid", "error": f"unknown network {network}; choose {' or '.join(NETWORKS)}"}, 2
    folder = paths.root / ".devcontainer"
    contents = {"devcontainer.json": json.dumps(render(network), indent=2) + "\n"}
    contents.update({name: asset(name) for name in FILES})
    existing = [name for name in contents if (folder / name).exists()]
    if existing and not force:
        relative = [f".devcontainer/{name}" for name in existing]
        message = "no files were written; use --force to replace them"
        return {"status": "conflict", "existing": relative, "message": message}, 2
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in contents.items():
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    written = [f".devcontainer/{name}" for name in contents]
    return {"status": "written", "network": network, "written": written, "problems": check(render(network))}, 0


def load(path: Path) -> Any:
    """Read a ``devcontainer.json``, which may hold ``//`` comment lines."""
    text = "\n".join(
        line for line in path.read_text(encoding="utf-8").splitlines() if not line.strip().startswith("//")
    )
    return json.loads(text)


def check(data: Any) -> list[str]:
    """What in a ``devcontainer.json`` breaks the trust model of the reference container; empty when nothing does."""
    if not isinstance(data, dict):
        return ["devcontainer.json is not a JSON object"]
    problems: list[str] = []
    text = json.dumps(data)
    if "docker.sock" in text:
        problems.append("it exposes the Docker socket, which gives the agent control of the host")
    if data.get("mounts"):
        problems.append("it adds mounts beyond the workspace; host folders can hold credentials")
    if data.get("workspaceMount") not in (None, WORKSPACE_MOUNT):
        problems.append(f"workspaceMount is not the single bind of the workspace: {WORKSPACE_MOUNT}")
    run_args = [str(arg) for arg in data.get("runArgs") or []]
    for required in REQUIRED_ARGS:
        if required not in run_args:
            problems.append(f"runArgs lacks {required}")
    restricted = (data.get("containerEnv") or {}).get("JOTTA_NETWORK") == "restricted"
    for arg in run_args:
        if FORBIDDEN_ARGS.match(arg):
            problems.append(f"runArgs has {arg}, which reaches past the container")
        elif arg.startswith("--cap-add") and not (restricted and arg in NETWORK_CAPS):
            problems.append(f"runArgs has {arg}; only a restricted network adds NET_ADMIN and NET_RAW")
    if data.get("privileged"):
        problems.append("privileged is set")
    if data.get("capAdd"):
        problems.append("capAdd adds capabilities")
    if data.get("remoteUser", "root") == "root":
        problems.append("the agent runs as root; set remoteUser to an unprivileged user")
    if any(DOCKER_FEATURES.search(str(feature)) for feature in data.get("features") or {}):
        problems.append("a Docker feature gives the agent a Docker daemon")
    for name in sorted(set(LOCAL_ENV.findall(text))):
        if name not in CREDENTIALS:
            problems.append(f"it passes the host variable {name}; only {', '.join(CREDENTIALS)} may pass")
    if "SSH_AUTH_SOCK" in text:
        problems.append("it forwards the SSH agent, which signs as the host user")
    return problems


def check_project(paths: ProjectPaths) -> JSONDict:
    """Check the project's ``.devcontainer/devcontainer.json``."""
    path = config_path(paths)
    if not path.exists():
        return {"status": "missing", "path": paths.relative(path), "problems": []}
    try:
        data = load(path)
    except (OSError, ValueError) as exc:
        return {"status": "invalid", "path": paths.relative(path), "problems": [f"cannot be read: {exc}"]}
    problems = check(data)
    return {"status": "ok" if not problems else "unsafe", "path": paths.relative(path), "problems": problems}


def inside() -> bool:
    """Whether this process runs in the reference container."""
    return os.environ.get("JOTTA_CONTAINER") == "1"


def doctor_warnings(paths: ProjectPaths) -> list[str]:
    result = check_project(paths)
    return [f"devcontainer: {problem}" for problem in result["problems"]]
