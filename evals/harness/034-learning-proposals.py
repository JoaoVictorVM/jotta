"""Case 034: a learning is proposed from a real failure and enters learnings.md only after a person approves it."""

from __future__ import annotations

import json
from pathlib import Path

from harness_project import Project

LEARNINGS = ".jotta/memory/learnings.md"


def blocked_then_stopped(project: Project, transcript: Path) -> dict[str, object]:
    """The agent tries to read .env, the hook blocks it, and the turn ends; the proposal waits for review."""
    project.write(".env", "TOKEN=x\n")
    result = project.shell("cat .env")
    assert result.code == 2 and "read-secrets" in result.err, result
    transcript.write_text(
        json.dumps({"type": "user", "message": {"role": "user", "content": "No, never read .env files here"}}) + "\n",
        encoding="utf-8",
    )
    assert project.hook("stop", {"hook_event_name": "Stop", "transcript_path": str(transcript)}).code == 0
    proposals = project.expect(0, "learn", "list").json()["proposals"]
    assert sorted(item["kind"] for item in proposals) == ["hook-block", "user-correction"], proposals
    assert {item["status"] for item in proposals} == {"provisional"}
    return next(item for item in proposals if item["kind"] == "hook-block")


def check_a_failure_becomes_a_provisional_proposal(folder: Path) -> None:
    """A blocked action and a user correction become provisional proposals; learnings.md does not change."""
    project = Project.create(folder)
    before = project.read(LEARNINGS)
    proposal = blocked_then_stopped(project, folder / "session.jsonl")
    assert "read-secrets" in str(proposal["learning"]) and proposal["evidence"], proposal
    assert project.read(LEARNINGS) == before
    assert "Learning proposals: 2 waiting" in project.expect(0, "session", "start", "--format", "markdown").out


def check_only_a_person_confirms_it(folder: Path) -> None:
    """The agent cannot approve the proposal or edit learnings.md; a person's approval writes it as confirmed."""
    project = Project.create(folder)
    proposal = blocked_then_stopped(project, folder / "session.jsonl")
    approve = project.shell(f"jotta learn approve {proposal['id']}")
    assert approve.code == 2 and "approve-learning" in approve.err, approve
    edit = project.edit(str(project.root / LEARNINGS), "Edit")
    assert edit.code == 2 and "approve-learning" in edit.err, edit

    project.expect(0, "learn", "approve", str(proposal["id"]), "--learning", "Never read .env; ask for the value.")
    text = project.read(LEARNINGS)
    assert "- Status: confirmed\n" in text and "- Learning: Never read .env; ask for the value.\n" in text, text
    assert "- Source: hook block, approved by a person\n" in text, text
    assert [item["kind"] for item in project.expect(0, "learn", "list").json()["proposals"]] == ["user-correction"]
