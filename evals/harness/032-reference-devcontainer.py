"""Case 032: the reference devcontainer. It passes its own trust check, and the agent cannot loosen it."""

from __future__ import annotations

import json
from pathlib import Path

from harness_project import Project


def check_the_generated_container_isolates_the_agent(folder: Path) -> None:
    """devcontainer init writes a container with only the workspace mounted, no capabilities and no host secrets."""
    project = Project.create(folder)
    result = project.expect(0, "devcontainer", "init", "--network", "restricted").json()
    assert (result["status"], result["problems"]) == ("written", []), result
    data = project.data(".devcontainer/devcontainer.json")
    assert data["mounts"] == [] and data["remoteUser"] == "node", data
    assert "--cap-drop=ALL" in data["runArgs"] and "--security-opt=no-new-privileges" in data["runArgs"], data
    assert "docker.sock" not in json.dumps(data)
    assert project.expect(0, "devcontainer", "check").json()["status"] == "ok"


def check_an_unsafe_edit_is_reported(folder: Path) -> None:
    """A Docker socket mount added by hand makes check fail and doctor warn."""
    project = Project.create(folder)
    project.expect(0, "devcontainer", "init")
    data = project.data(".devcontainer/devcontainer.json")
    data["mounts"] = ["source=/var/run/docker.sock,target=/var/run/docker.sock,type=bind"]
    project.write(".devcontainer/devcontainer.json", json.dumps(data))
    assert project.expect(1, "devcontainer", "check").json()["status"] == "unsafe"
    assert "devcontainer: it exposes the Docker socket" in project.expect(0, "doctor").out


def check_the_agent_cannot_change_its_container(folder: Path) -> None:
    """The pre-tool-use hook blocks the agent from editing .devcontainer/ or regenerating it."""
    project = Project.create(folder)
    project.expect(0, "devcontainer", "init")
    edit = project.edit(str(project.root / ".devcontainer" / "devcontainer.json"), "Write")
    assert edit.code == 2 and "edit-container" in edit.err, edit
    shell = project.shell("jotta devcontainer init --network open --force")
    assert shell.code == 2 and "edit-container" in shell.err, shell
