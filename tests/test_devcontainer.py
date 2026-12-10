from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from jotta.cli import main
from jotta.commands import loop_summary
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict
from jotta.isolation import devcontainer


def jotta(project: Path, capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, JSONDict]:
    code = main(["--root", str(project), *args])
    out = capsys.readouterr().out
    return code, json.loads(out[out.index("{") :]) if "{" in out else {}


def config(project: Path) -> JSONDict:
    return dict(json.loads((project / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8")))


def test_init_writes_a_container_that_passes_its_own_check(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, result = jotta(project, capsys, "devcontainer", "init")
    assert (code, result["status"], result["problems"]) == (0, "written", [])
    assert sorted(result["written"]) == [
        ".devcontainer/Dockerfile",
        ".devcontainer/allowed-domains.txt",
        ".devcontainer/devcontainer.json",
        ".devcontainer/init-firewall.sh",
    ]
    data = config(project)
    assert data["mounts"] == [] and data["workspaceMount"] == devcontainer.WORKSPACE_MOUNT
    assert data["remoteUser"] == "node" and data["containerEnv"]["JOTTA_NETWORK"] == "open"
    assert "--cap-drop=ALL" in data["runArgs"] and not any("NET_ADMIN" in arg for arg in data["runArgs"])
    assert set(data["remoteEnv"]) == set(devcontainer.CREDENTIALS)
    dockerfile = (project / ".devcontainer" / "Dockerfile").read_text(encoding="utf-8")
    assert "docker.sock" not in dockerfile and "JOTTA_CONTAINER=1" in dockerfile

    code, result = jotta(project, capsys, "devcontainer", "check")
    assert (code, result["status"], result["inside"]) == (0, "ok", False)

    code, result = jotta(project, capsys, "devcontainer", "init", "--network", "restricted")
    assert (code, result["status"]) == (2, "conflict")
    code, result = jotta(project, capsys, "devcontainer", "init", "--network", "restricted", "--force")
    assert (code, result["problems"]) == (0, [])
    data = config(project)
    assert data["containerEnv"]["JOTTA_NETWORK"] == "restricted"
    assert {"--cap-add=NET_ADMIN", "--cap-add=NET_RAW"} <= set(data["runArgs"])


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"mounts": ["source=/var/run/docker.sock,target=/var/run/docker.sock,type=bind"]}, "Docker socket"),
        ({"mounts": ["source=${localEnv:HOME}/.ssh,target=/mnt/ssh,type=bind"]}, "mounts beyond"),
        ({"workspaceMount": "source=/,target=/workspace,type=bind"}, "single bind"),
        ({"runArgs": ["--security-opt=no-new-privileges"]}, "lacks --cap-drop=ALL"),
        ({"runArgs": [*devcontainer.REQUIRED_ARGS, "--privileged"]}, "--privileged"),
        ({"runArgs": [*devcontainer.REQUIRED_ARGS, "--network=host"]}, "--network=host"),
        ({"runArgs": [*devcontainer.REQUIRED_ARGS, "-v", "/home:/home"]}, "-v"),
        ({"runArgs": [*devcontainer.REQUIRED_ARGS, "--cap-add=NET_ADMIN"]}, "only a restricted network"),
        ({"remoteUser": "root"}, "runs as root"),
        ({"features": {"ghcr.io/devcontainers/features/docker-in-docker:2": {}}}, "Docker daemon"),
        ({"remoteEnv": {"GH_TOKEN": "${localEnv:GH_TOKEN}"}}, "host variable GH_TOKEN"),
        ({"containerEnv": {"SSH_AUTH_SOCK": "/ssh-agent"}}, "SSH agent"),
    ],
)
def test_check_finds_what_breaks_the_trust_model(change: JSONDict, problem: str) -> None:
    data = {**devcontainer.render("open"), **change}
    problems = devcontainer.check(data)
    assert any(problem in item for item in problems), problems


def test_doctor_warns_about_an_unsafe_container(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert devcontainer.doctor_warnings(ProjectPaths(project)) == []
    jotta(project, capsys, "devcontainer", "init")
    path = project / ".devcontainer" / "devcontainer.json"
    data = config(project)
    data["mounts"] = ["source=/var/run/docker.sock,target=/var/run/docker.sock,type=bind"]
    path.write_text("// edited by hand\n" + json.dumps(data), encoding="utf-8")
    code, result = jotta(project, capsys, "devcontainer", "check")
    assert (code, result["status"]) == (1, "unsafe")
    assert main(["--root", str(project), "doctor"]) == 0
    assert "WARNING: devcontainer: it exposes the Docker socket" in capsys.readouterr().out
    path.write_text("{broken", encoding="utf-8")
    assert jotta(project, capsys, "devcontainer", "check")[1]["status"] == "invalid"


def test_the_loop_records_whether_it_runs_in_the_container(
    project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state: JSONDict = {
        "loop_id": "loop-1",
        "status": "completed",
        "stop_reason": "done",
        "agent": "claude",
        "profile": "lean",
        "started_at": "a",
        "finished_at": "b",
        "iterations": 0,
        "completed": [],
        "blocked": [],
        "attempts": [],
        "scope_checks": None,
        "container": False,
    }
    paths = ProjectPaths(project)
    assert "- Isolation: none; autonomous runs belong in the reference container" in loop_summary.render(paths, state)
    assert "- Isolation: the Jotta devcontainer" in loop_summary.render(paths, {**state, "container": True})
    monkeypatch.setenv("JOTTA_CONTAINER", "1")
    assert devcontainer.inside()


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX shell")
def test_the_firewall_script_is_valid_and_leaves_the_network_open_by_default(project: Path) -> None:
    devcontainer.init(ProjectPaths(project))
    script = project / ".devcontainer" / "init-firewall.sh"
    shell = shutil.which("sh")
    assert shell is not None
    assert subprocess.run([shell, "-n", str(script)], check=False).returncode == 0
    result = subprocess.run([shell, str(script)], capture_output=True, text=True, env={"PATH": ""}, check=False)
    assert (result.returncode, result.stdout.strip()) == (0, "jotta devcontainer: network open")
