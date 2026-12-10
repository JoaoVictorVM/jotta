from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

from jotta.cli import main
from jotta.commands import session
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict
from jotta.hooks.guard import evaluate
from jotta.memory import learnings

PYTHON = f'"{sys.executable}"'
FAILING = f"{PYTHON} -c \"import sys; print('AssertionError: total is 3'); sys.exit(1)\""
PRD = """# PRD

| ID | Feature | Priority | Dependencies |
|---|---|---|---|
| F03 | Tela inicial | 1 | none |
"""


def jotta(project: Path, capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, JSONDict]:
    code = main(["--root", str(project), *args])
    out = capsys.readouterr().out
    return code, json.loads(out[out.index("{") :]) if "{" in out else {}


def hook_log(project: Path, *records: JSONDict) -> None:
    log = project / ".jotta" / "runtime" / "logs" / "hooks.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as handle:
        for item in records:
            handle.write(json.dumps(item) + "\n")


def block(rule: str = "read-secrets", command: str = "cat .env") -> JSONDict:
    return {
        "time": "2026-12-10T10:00:00Z",
        "event": "pre-tool-use",
        "tool": "Bash",
        "input": json.dumps({"command": command}),
        "decision": "block",
        "rule": rule,
        "reason": "'.env' may hold credentials",
    }


def claude_transcript(path: Path, *messages: object) -> Path:
    lines = [json.dumps({"type": "user", "message": {"role": "user", "content": message}}) for message in messages]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_a_hook_block_becomes_one_provisional_proposal(project: Path) -> None:
    paths = ProjectPaths(project)
    hook_log(project, block(), {**block(), "decision": "warn", "rule": "scope"})
    created = learnings.scan(paths)
    assert [item["kind"] for item in created] == ["hook-block"]
    proposal = created[0]
    assert proposal["status"] == "provisional" and proposal["scope"] == "process"
    assert "read-secrets" in proposal["learning"] and "cat .env" in proposal["learning"]
    assert proposal["evidence"] == [".jotta/runtime/logs/hooks.jsonl:1"]

    assert learnings.scan(paths) == []
    hook_log(project, block(command="type .env"))
    assert learnings.scan(paths) == []
    [stored] = learnings.pending(paths)
    assert stored["occurrences"] == 2 and stored["evidence"][-1] == ".jotta/runtime/logs/hooks.jsonl:3"


def test_a_quality_failure_is_proposed_when_it_repeats(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    paths = ProjectPaths(project)
    gates = project / ".jotta" / "sensors" / "computational" / "gates.json"
    data = json.loads(gates.read_text(encoding="utf-8"))
    data["profiles"]["smoke"] = [FAILING]
    gates.write_text(json.dumps(data), encoding="utf-8")
    main(["--root", str(project), "quality", "smoke"])
    assert learnings.scan(paths) == []
    main(["--root", str(project), "quality", "smoke"])
    capsys.readouterr()
    [proposal] = learnings.scan(paths)
    assert proposal["kind"] == "quality-failure" and proposal["scope"] == "code"
    assert "failed 2 times with: AssertionError: total is 3" in proposal["learning"]
    assert len(proposal["evidence"]) == 2 and all("receipts/" in item for item in proposal["evidence"])


def test_a_task_that_failed_before_completing_is_proposed(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / ".planning" / "PRD.md").write_text(PRD, encoding="utf-8")
    gates = project / ".jotta" / "sensors" / "computational" / "gates.json"
    data = json.loads(gates.read_text(encoding="utf-8"))
    data["prepare"] = {"require_green_smoke": False}
    gates.write_text(json.dumps(data), encoding="utf-8")
    assert jotta(project, capsys, "sync-tasks")[0] == 0
    assert jotta(project, capsys, "prepare", "F03")[0] == 0
    blocked = ("checkpoint", "--status", "blocked", "--blocker", "the fixture database is missing")
    jotta(project, capsys, *blocked)
    paths = ProjectPaths(project)
    assert learnings.scan(paths) == []
    jotta(project, capsys, "checkpoint", "--status", "completed")
    [proposal] = learnings.scan(paths)
    assert proposal["kind"] == "task-retry"
    assert "F03 was blocked (the fixture database is missing)" in proposal["learning"]
    task = json.loads(paths.tasks.read_text(encoding="utf-8"))["tasks"][0]
    assert [item["status"] for item in task["evidence"]] == ["blocked", "completed"]


def test_user_corrections_are_read_from_claude_and_codex_transcripts(project: Path, tmp_path: Path) -> None:
    paths = ProjectPaths(project)
    claude = claude_transcript(
        tmp_path / "claude.jsonl",
        "Fix the pagination bug",
        "No, never edit the generated files under dist/",
        [{"type": "tool_result", "content": "No such file"}],
        "<command-name>/clear</command-name>",
        [{"type": "text", "text": "Não, use pnpm em vez de npm"}],
    )
    created = learnings.scan(paths, claude)
    assert [item["learning"] for item in created] == [
        "No, never edit the generated files under dist/",
        "Não, use pnpm em vez de npm",
    ]
    assert created[0]["evidence"] == ["claude.jsonl:2"] and created[0]["source"] == "user correction"
    assert learnings.scan(paths, claude) == []

    codex = tmp_path / "rollout.jsonl"
    entry = {
        "type": "message",
        "role": "user",
        "content": [{"type": "input_text", "text": "Actually, keep the old API"}],
    }
    codex.write_text(json.dumps({"type": "response_item", "payload": entry}) + "\n", encoding="utf-8")
    [proposal] = learnings.scan(paths, codex)
    assert proposal["learning"] == "Actually, keep the old API"
    assert learnings.scan(paths, tmp_path / "missing.jsonl") == []


def test_approving_writes_a_confirmed_entry_and_rejecting_is_final(
    project: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    paths = ProjectPaths(project)
    claude = claude_transcript(tmp_path / "t.jsonl", "Stop using npm here", "Don't add comments in Portuguese")
    first, second = learnings.scan(paths, claude)

    code, result = jotta(project, capsys, "learn", "list")
    assert code == 0 and [item["id"] for item in result["proposals"]] == [first["id"], second["id"]]
    code, result = jotta(
        project, capsys, "learn", "approve", first["id"], "--title", "Package manager", "--learning", "Use pnpm."
    )
    assert code == 0 and result["proposal"]["status"] == "confirmed"
    text = learnings.learnings_path(paths).read_text(encoding="utf-8")
    entry, template = text.index("Package manager"), text.index("## Template")
    assert entry < template
    assert "- Status: confirmed\n- Source: user correction, approved by a person\n" in text
    assert "- Evidence: t.jsonl:1\n- Learning: Use pnpm.\n" in text
    assert jotta(project, capsys, "learn", "approve", first["id"]) == (
        2,
        {"status": "invalid", "error": f"{first['id']} is already confirmed"},
    )

    code, result = jotta(project, capsys, "learn", "reject", second["id"], "--reason", "one-off")
    assert code == 0 and result["proposal"]["reason"] == "one-off"
    assert jotta(project, capsys, "learn", "reject", "L-nope")[1]["error"] == "no learning proposal L-nope"
    claude_transcript(
        claude, "Stop using npm here", "Don't add comments in Portuguese", "Don't add comments in Portuguese"
    )
    assert learnings.scan(paths, claude) == []
    assert jotta(project, capsys, "learn", "list")[1]["proposals"] == []
    statuses = [item["status"] for item in jotta(project, capsys, "learn", "list", "--all")[1]["proposals"]]
    assert statuses == ["confirmed", "rejected"]


def test_learnings_without_a_template_section_are_appended(project: Path) -> None:
    paths = ProjectPaths(project)
    learnings.learnings_path(paths).write_text("# Learnings\n", encoding="utf-8")
    proposal = learnings.propose(paths, "Merge strategy", "Use merge commits.", "GitHub", "docs/decisions/0001.md")
    assert learnings.propose(paths, "Merge strategy", "Use merge commits.", "GitHub", "again")["occurrences"] == 2
    learnings.approve(paths, proposal["id"], applies_to="product-orchestrator")
    text = learnings.learnings_path(paths).read_text(encoding="utf-8")
    assert text.startswith("# Learnings\n\n## ") and text.endswith("- Applies to: product-orchestrator\n")


def test_the_cli_scans_and_proposes(project: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    transcript = claude_transcript(tmp_path / "t.jsonl", "Wrong, the port is 4100")
    code, result = jotta(project, capsys, "learn", "scan", "--transcript", str(transcript))
    assert code == 0 and result["pending"] == 1 and result["created"][0]["learning"] == "Wrong, the port is 4100"
    args = ("learn", "propose", "--title", "Ports", "--learning", "Apps use 4100-4199.", "--evidence", "config.yaml")
    code, result = jotta(project, capsys, *args)
    assert code == 0 and result["proposal"]["source"] == "proposed" and result["proposal"]["scope"] == "project"


def test_the_stop_hook_proposes_from_its_transcript(
    project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    transcript = claude_transcript(tmp_path / "session.jsonl", "No, do not touch the migrations")
    payload = {"hook_event_name": "Stop", "cwd": str(project), "transcript_path": str(transcript)}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    assert main(["hook", "stop"]) == 0
    [proposal] = learnings.pending(ProjectPaths(project))
    assert proposal["learning"] == "No, do not touch the migrations"


def test_a_scan_error_never_fails_the_stop_hook(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*_: object) -> list[JSONDict]:
        raise OSError("disk full")

    monkeypatch.setattr(learnings, "scan", broken)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"hook_event_name": "Stop", "cwd": str(project)})))
    assert main(["hook", "stop"]) == 0
    assert "could not propose learnings: disk full" in capsys.readouterr().err


def test_the_session_start_reports_pending_proposals(project: Path) -> None:
    paths = ProjectPaths(project)
    learnings.propose(paths, "Ports", "Apps use 4100-4199.", "project", "config.yaml")
    report, _ = session.start(paths, skip_init=True)
    assert report["learning_proposals"] == 1
    assert "- Learning proposals: 1 waiting for the user's review (`jotta learn list`)" in session.context(report)


@pytest.mark.parametrize(
    "command",
    ["jotta learn approve L-1234abcd", "jotta --root . learn reject L-1234abcd", "python -m jotta learn approve L-1"],
)
def test_the_agent_cannot_approve_or_reject(tmp_path: Path, command: str) -> None:
    decision = evaluate({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}, tmp_path)
    assert (decision.allowed, decision.rule) == (False, "approve-learning")


def test_the_agent_cannot_edit_the_learnings_file(tmp_path: Path) -> None:
    def edit(tool: str, path: str) -> bool:
        payload = {"tool_name": tool, "tool_input": {"file_path": path}, "cwd": str(tmp_path)}
        return evaluate(payload, tmp_path).allowed

    assert not edit("Edit", ".jotta/memory/learnings.md")
    assert not edit("Write", str(tmp_path / ".jotta" / "memory" / "learnings.md"))
    assert edit("Read", ".jotta/memory/learnings.md")
    assert edit("Edit", "docs/learnings.md")
    for command in ("jotta learn list", "jotta learn propose --title T --learning L --evidence E", "jotta learn scan"):
        assert evaluate(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}, tmp_path
        ).allowed
