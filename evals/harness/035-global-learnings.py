"""Case 035: a preference approved as global in one project reaches the tasks of another project it applies to."""

from __future__ import annotations

import json
from pathlib import Path

from harness_project import Project


def approve_global(project: Project, title: str, learning: str, *tags: str) -> None:
    proposal = project.expect(
        0, "learn", "propose", "--title", title, "--learning", learning, "--evidence", "the user said so"
    ).json()["proposal"]
    options = ["--tags", ",".join(tags)] if tags else []
    project.expect(0, "learn", "approve", proposal["id"], "--global", *options)


def packet(project: Project) -> dict[str, object]:
    project.expect(0, "quality", "smoke")
    project.expect(0, "prepare", "F01")
    return dict(project.data(".jotta/runtime/context/f01-implementer.json"))


def shared_home(*projects: Project) -> None:
    for project in projects:
        project.extra_env["JOTTA_HOME"] = str(projects[0].root.parent / "jotta-home")


def check_a_global_preference_reaches_another_project(folder: Path) -> None:
    """A preference approved with --global in one project is in the context packet of a task in another."""
    first, second = Project.create(folder / "first"), Project.create(folder / "second")
    shared_home(first, second)
    approve_global(first, "Commit language", "Write commit descriptions in lowercase pt-BR.")
    learnings = packet(second)["global_learnings"]
    assert [item["learning"] for item in learnings] == ["Write commit descriptions in lowercase pt-BR."], learnings
    assert "Commit language" not in second.read(".jotta/memory/learnings.md")


def check_only_relevant_global_learnings_reach_a_task(folder: Path) -> None:
    """A tagged global learning reaches only the tasks whose PRD, spec or stack mention one of its tags."""
    first, second = Project.create(folder / "first"), Project.create(folder / "second")
    shared_home(first, second)
    approve_global(first, "Python tooling", "Use uv to run Python tools.", "python", "uv")
    assert packet(second)["global_learnings"] == []
    second.write("pyproject.toml", '[project]\nname = "second"\n')
    [learning] = packet(second)["global_learnings"]
    assert learning["reason"] == "matched python", json.dumps(learning)


def check_the_agent_cannot_write_global_learnings(folder: Path) -> None:
    """The agent cannot approve a proposal as global or edit the global file; only a person promotes a learning."""
    project = Project.create(folder)
    shared_home(project)
    result = project.shell("jotta learn approve L-1234abcd --global")
    assert result.code == 2 and "approve-learning" in result.err, result
    edit = project.edit(str(project.root.parent / "jotta-home" / "learnings.md"), "Write")
    assert edit.code == 2 and "approve-learning" in edit.err, edit
