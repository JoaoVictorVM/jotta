from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from jotta.cli import main
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict
from jotta.quality import freshness

PYTHON = f'"{sys.executable}"'
PASSING = f'{PYTHON} -c "print(1)"'
FAILING = f'{PYTHON} -c "import sys; sys.exit(1)"'
PRD = """# PRD

| ID | Feature | Priority | Dependencies |
|---|---|---|---|
| F01 | Login | 1 | none |
| F02 | Tela inicial | 1 | none |
"""


def git(root: Path, *args: str) -> None:
    identity = ["-c", "user.name=Jotta Test", "-c", "user.email=test@jotta.invalid"]
    subprocess.run(["git", *identity, *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(project: Path) -> Path:
    """A Git project with two independent tasks, where the harness folders are excluded as `jotta install` does."""
    (project / ".planning" / "PRD.md").write_text(PRD, encoding="utf-8")
    (project / "app.py").write_text("print('app')\n", encoding="utf-8")
    git(project, "init", "-q")
    (project / ".git" / "info" / "exclude").write_text(".jotta/\n.planning/\n", encoding="utf-8")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "chore: first commit")
    return project


def set_gates(project: Path, smoke: list[str], **sections: object) -> None:
    path = project / ".jotta" / "sensors" / "computational" / "gates.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["profiles"]["smoke"] = smoke
    data.update(sections)
    path.write_text(json.dumps(data), encoding="utf-8")


def prepare(project: Path, task: str, capsys: pytest.CaptureFixture[str]) -> tuple[int, JSONDict]:
    code = main(["--root", str(project), "prepare", task])
    out = capsys.readouterr().out
    return code, json.loads(out[out.index("{") :])


def smoke(project: Path, capsys: pytest.CaptureFixture[str]) -> int:
    code = main(["--root", str(project), "quality", "smoke"])
    capsys.readouterr()
    return code


def test_a_new_task_waits_for_a_passing_smoke(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    set_gates(repo, [PASSING])
    code, result = prepare(repo, "F01", capsys)
    assert (code, result["status"], result["smoke"]["status"]) == (1, "blocked", "missing")
    assert "jotta session start" in result["smoke"]["instruction"]
    assert not (repo / ".jotta" / "runtime" / "context" / "f01-implementer.json").exists()

    assert smoke(repo, capsys) == 0
    code, result = prepare(repo, "F01", capsys)
    assert (code, result["smoke"]["status"]) == (0, "green")
    assert result["smoke"]["receipt"].startswith(".jotta/runtime/receipts/")
    packet = json.loads((repo / ".jotta" / "runtime" / "context" / "f01-implementer.json").read_text("utf-8"))
    assert packet["smoke"]["status"] == "green"


def test_a_failed_smoke_blocks_a_new_task_but_not_the_current_one(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    set_gates(repo, [PASSING])
    smoke(repo, capsys)
    assert prepare(repo, "F01", capsys)[0] == 0
    set_gates(repo, [FAILING])
    assert smoke(repo, capsys) == 1
    code, result = prepare(repo, "F01", capsys)
    assert (code, result["smoke"]) == (0, None)
    code, result = prepare(repo, "F02", capsys)
    assert (code, result["smoke"]["status"]) == (1, "red")
    assert "has status `failed`" in result["smoke"]["reason"]


def test_a_receipt_from_other_files_or_commands_is_stale(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    set_gates(repo, [PASSING])
    smoke(repo, capsys)
    (repo / "app.py").write_text("print('changed')\n", encoding="utf-8")
    code, result = prepare(repo, "F01", capsys)
    assert (code, result["smoke"]["status"]) == (1, "stale")
    assert result["smoke"]["reason"] == "the files changed since the last receipt"

    smoke(repo, capsys)
    git(repo, "commit", "-qam", "feat: muda o app")
    (repo / ".jotta" / "notes.txt").write_text("harness files do not count\n", encoding="utf-8")
    assert prepare(repo, "F01", capsys)[1]["smoke"]["status"] == "green"

    set_gates(repo, [PASSING, PASSING])
    code, result = prepare(repo, "F02", capsys)
    assert (code, result["smoke"]["status"]) == (1, "stale")
    assert "other commands" in result["smoke"]["reason"]


def test_an_old_receipt_is_stale_unless_the_age_is_unlimited(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    set_gates(repo, [PASSING])
    smoke(repo, capsys)
    [receipt] = (repo / ".jotta" / "runtime" / "receipts").glob("*.json")
    old = time.time() - 5 * 3600
    os.utime(receipt, (old, old))
    code, result = prepare(repo, "F01", capsys)
    assert (code, result["smoke"]["reason"]) == (1, "the last receipt is older than 240 minutes")
    set_gates(repo, [PASSING], prepare={"smoke_max_age_minutes": None})
    assert prepare(repo, "F01", capsys)[1]["smoke"]["status"] == "green"


def test_outside_git_an_edit_after_the_receipt_makes_it_stale(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / ".planning" / "PRD.md").write_text(PRD, encoding="utf-8")
    set_gates(project, [PASSING])
    smoke(project, capsys)
    paths = ProjectPaths(project)
    assert freshness.smoke_gate(paths, json.loads(paths.gates.read_text(encoding="utf-8")))["status"] == "green"
    state = paths.state / "post-edit.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"last_edit_at": time.time() + 60}), encoding="utf-8")
    code, result = prepare(project, "F01", capsys)
    assert (code, result["smoke"]["reason"]) == (1, "the code was edited after the last receipt")


def test_an_empty_smoke_or_a_disabled_check_does_not_block(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, result = prepare(repo, "F01", capsys)
    assert (code, result["smoke"]["status"]) == (0, "unverified")
    set_gates(repo, [FAILING], prepare={"require_green_smoke": False})
    smoke(repo, capsys)
    code, result = prepare(repo, "F02", capsys)
    assert (code, result["smoke"]["status"]) == (0, "off")


def test_a_skipped_receipt_of_an_empty_profile_does_not_hide_the_smoke(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    set_gates(repo, [PASSING])
    smoke(repo, capsys)
    assert main(["--root", str(repo), "quality", "feature"]) == 0
    assert capsys.readouterr().out.count('"skipped"') == 1
    code, result = prepare(repo, "F01", capsys)
    assert (code, result["smoke"]["status"]) == (0, "green")
    assert result["smoke"]["receipt"].endswith("-smoke.json")
