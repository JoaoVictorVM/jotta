from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from jotta.cli import main
from jotta.commands import session
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict

PYTHON = f'"{sys.executable}"'
PASSING = f'{PYTHON} -c "print(1)"'
FAILING = f"{PYTHON} -c \"import sys; print('error: smoke broke'); sys.exit(1)\""


def set_smoke(project: Path, commands: list[str]) -> None:
    path = project / ".jotta" / "sensors" / "computational" / "gates.json"
    gates = json.loads(path.read_text(encoding="utf-8"))
    gates["profiles"]["smoke"] = commands
    path.write_text(json.dumps(gates), encoding="utf-8")


def write_init(project: Path, *, exit_code: int = 0) -> None:
    """Init scripts for both platforms that print a line and exit with ``exit_code``."""
    (project / ".jotta" / "init.sh").write_text(f"echo installing\nexit {exit_code}\n", encoding="utf-8")
    (project / ".jotta" / "init.ps1").write_text(f"Write-Output installing\nexit {exit_code}\n", encoding="utf-8")


def git(project: Path, *args: str) -> None:
    identity = ["-c", "user.name=Jotta Test", "-c", "user.email=test@jotta.invalid"]
    subprocess.run(["git", *identity, *args], cwd=project, check=True, capture_output=True)


def start(project: Path, capsys: pytest.CaptureFixture[str], *extra: str) -> tuple[int, JSONDict]:
    code = main(["--root", str(project), "session", "start", *extra])
    report: JSONDict = json.loads(capsys.readouterr().out)
    return code, report


def test_a_verified_project_continues(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "chore: first commit")
    main(["--root", str(project), "sync-tasks"])
    capsys.readouterr()
    write_init(project)
    set_smoke(project, [PASSING])
    code, report = start(project, capsys)
    assert (code, report["status"], report["next_action"]) == (0, "green", "continue")
    assert report["init"]["status"] == "passed"
    assert report["init"]["summary"] == ["installing"]
    assert report["init"]["full_log"].startswith(".jotta/runtime/logs/")
    assert report["smoke"]["status"] == "passed"
    assert report["progress"] == {
        "tasks": {"pending": 1, "ready": 2},
        "run_status": None,
        "current_task": None,
        "blocker": None,
    }
    [commit] = report["recent_commits"]
    assert commit.endswith(" chore: first commit")
    saved = json.loads((project / ".jotta" / "runtime" / "state" / "session.json").read_text(encoding="utf-8"))
    assert saved["next_action"] == "continue"


def test_a_failing_smoke_makes_fixing_the_project_the_first_task(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    set_smoke(project, [FAILING])
    code, report = start(project, capsys)
    assert (code, report["status"], report["next_action"]) == (1, "red", "fix-project")
    assert report["init"]["status"] == "skipped"
    assert report["recent_commits"] == []
    assert "Before any new task, fix it" in report["instruction"]
    main(["--root", str(project), "session", "start", "--format", "markdown"])
    text = capsys.readouterr().out
    assert text.startswith("# Jotta session start: red\n")
    assert "## Smoke output" in text
    assert "error: smoke broke" in text
    assert text.rstrip().endswith("do not build on top of the failure.")


def test_a_failing_init_is_red_even_with_a_green_smoke(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_init(project, exit_code=3)
    set_smoke(project, [PASSING])
    code, report = start(project, capsys)
    assert (code, report["next_action"]) == (1, "fix-project")
    assert (report["init"]["status"], report["init"]["exit_code"]) == ("failed", 3)
    text = session.context(report)
    assert "## Init output" in text and "installing" in text
    code, report = start(project, capsys, "--skip-init")
    assert (code, report["init"]["status"], report["next_action"]) == (0, "skipped", "continue")


def test_an_empty_smoke_leaves_the_project_unverified(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, report = start(project, capsys)
    assert (code, report["status"], report["next_action"]) == (0, "unverified", "configure-smoke")
    run = project / ".jotta" / "runtime" / "state" / "current-run.json"
    run.write_text(json.dumps({"status": "blocked", "current_task": "F02", "blocker": "budget"}), encoding="utf-8")
    _, report = start(project, capsys)
    text = session.context(report)
    assert "- Run: blocked, current task F02" in text
    assert "- Blocker: budget" in text
    assert "- Tasks: none synced" in text


def test_an_init_that_hangs_or_cannot_start_is_red(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = ProjectPaths(project)
    hang = [sys.executable, "-c", "import time; print('waiting', flush=True); time.sleep(30)"]
    monkeypatch.setattr(session, "init_command", lambda _paths: hang)
    result = session.run_init(paths, timeout=1)
    assert (result["status"], result["exit_code"]) == ("timeout", None)
    monkeypatch.setattr(session, "init_command", lambda _paths: [str(project / "missing-program")])
    assert session.run_init(paths)["status"] == "failed"
    assert session.next_action({"status": "timeout"}, {"status": "passed"}) == "fix-project"


def test_the_init_command_follows_the_platform(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = ProjectPaths(project)
    for name in ("nt", "posix"):
        monkeypatch.setattr("jotta.commands.session.os.name", name)
        assert session.init_command(paths) is None
    write_init(project)
    monkeypatch.setattr("jotta.commands.session.os.name", "posix")
    assert session.init_command(paths) == ["sh", str(project / ".jotta" / "init.sh")]
    monkeypatch.setattr("jotta.commands.session.os.name", "nt")
    command = session.init_command(paths)
    assert command is not None and command[0] == "powershell" and command[-1].endswith("init.ps1")


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_the_session_start_hook_hands_the_report_to_the_agent(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, agent: str
) -> None:
    set_smoke(project, [FAILING])
    payload = {"hook_event_name": "SessionStart", "source": "startup", "cwd": str(project)}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    assert main(["hook", "session-start", "--agent", agent]) == 0
    output = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert output["hookEventName"] == "SessionStart"
    assert output["additionalContext"].startswith("# Jotta session start: red\n")


def test_the_session_start_hook_is_silent_outside_a_project(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"cwd": str(tmp_path)})))
    assert main(["hook", "session-start"]) == 0
    assert capsys.readouterr().out == ""
