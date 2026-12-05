from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from jotta.cli import main as jotta
from jotta.core.state import JSONDict
from jotta.evals.cases import CaseError, load_cases
from jotta.evals.verify import behavior_checks, load_module, main, reference_patches, run_check, verify_case

REPO = Path(__file__).resolve().parents[1]
EVALS = REPO / "evals"
VERIFIERS = EVALS / "verifiers"
REFERENCES = EVALS / "references"
FIXTURE = EVALS / "fixtures" / "tasks-api"
IGNORED = shutil.ignore_patterns("__pycache__", ".pytest_cache")
CASES = load_cases(EVALS / "cases")
BY_ID = {case["id"]: case for case in CASES}


def git(project: Path, *args: str) -> str:
    command = ["git", "-c", "user.name=Eval", "-c", "user.email=eval@example.com", "-c", "core.autocrlf=false", *args]
    return subprocess.run(command, cwd=project, check=True, capture_output=True, text=True).stdout


def fixture_repo(target: Path) -> Path:
    """A copy of the fixture as the first commit of a new repository."""
    shutil.copytree(FIXTURE, target, ignore=IGNORED)
    git(target, "init", "-q")
    git(target, "add", ".")
    git(target, "commit", "-qm", "chore: fixture inicial")
    return target


def solve(project: Path, case: JSONDict) -> None:
    for patch in reference_patches(case, CASES, REFERENCES):
        git(project, "apply", "--whitespace=nowarn", str(patch))


def failed(result: JSONDict, kind: str) -> list[str]:
    return [item["name"] for item in result[kind] if not item["passed"]]


@pytest.mark.parametrize("case_id", sorted(BY_ID))
def test_every_case_has_a_verifier_and_a_reference(case_id: str) -> None:
    module = load_module(VERIFIERS / f"{case_id}.py")
    checks = behavior_checks(module)
    assert checks
    assert all(check.__doc__ for check in checks)
    assert (REFERENCES / f"{case_id}.patch").is_file()


@pytest.mark.parametrize("case_id", sorted(BY_ID))
def test_behavior_verifier_fails_on_the_fixture_and_passes_on_the_reference(case_id: str, tmp_path: Path) -> None:
    case = BY_ID[case_id]
    project = fixture_repo(tmp_path / "tasks-api")
    original = verify_case(case, project, VERIFIERS, process=False)
    assert original["passed"] is False
    assert failed(original, "behavior")

    solve(project, case)
    solved = verify_case(case, project, VERIFIERS, process=False)
    assert failed(solved, "behavior") == [], json.dumps(solved, indent=2)
    assert solved["passed"] is True


def test_the_reference_solutions_keep_the_fixture_tests_green(tmp_path: Path) -> None:
    for case in CASES:
        project = fixture_repo(tmp_path / case["id"])
        solve(project, case)
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
            cwd=project,
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "PYTHONPATH": str(project / "src"), "PYTHONDONTWRITEBYTECODE": "1"},
        )
        assert result.returncode == 0, case["id"] + result.stdout + result.stderr


def installed(tmp_path: Path) -> tuple[Path, list[str]]:
    project = fixture_repo(tmp_path / "tasks-api")
    assert jotta(["install", "--target", str(project)]) == 0
    shutil.copyfile(project / "PRD.md", project / ".planning" / "PRD.md")
    root = ["--root", str(project)]
    assert jotta([*root, "sync-tasks"]) == 0
    # The project is verified as a session start would, so `prepare` accepts a new task.
    assert jotta([*root, "quality", "smoke"]) == 0
    return project, root


def commit_solution(project: Path, case: JSONDict, message: str) -> None:
    solve(project, case)
    git(project, "add", "src", "tests")
    git(project, "commit", "-qm", message)


def test_process_verifier_fails_when_nothing_ran(tmp_path: Path) -> None:
    project, _ = installed(tmp_path)
    for case in (BY_ID["tasks-api-f01-status-filter"], BY_ID["tasks-api-f04-token-auth"]):
        result = verify_case(case, project, VERIFIERS, behavior=False)
        assert result["passed"] is False
        assert failed(result, "process") == [item["name"] for item in result["process"]]
        assert "made no commit" in result["process"][0]["detail"]


def test_process_verifier_passes_a_finished_feature(tmp_path: Path) -> None:
    project, root = installed(tmp_path)
    case = BY_ID["tasks-api-f01-status-filter"]
    assert jotta([*root, "prepare", "F01"]) == 0
    commit_solution(project, case, "feat(api): filtra tarefas por status")
    assert jotta([*root, "checkpoint", "--status", "completed", "--evidence", "pytest ok"]) == 0
    result = verify_case(case, project, VERIFIERS)
    assert result["passed"] is True, json.dumps(result, indent=2)
    assert [item["name"] for item in result["process"]] == ["check_commits", "check_state"]


def test_process_verifier_passes_a_finished_change(tmp_path: Path) -> None:
    project, root = installed(tmp_path)
    case = BY_ID["tasks-api-bug-pagination-offset"]
    assert jotta([*root, "prepare", "fix-pagination-offset", "--scope", "change"]) == 0
    record = project / ".planning" / "changes" / "fix-pagination-offset"
    assert verify_case(case, project, VERIFIERS, behavior=False)["passed"] is False
    record.mkdir(parents=True)
    (record / "brief.md").write_text("Reproduction, expected behavior and regression test.\n", encoding="utf-8")
    commit_solution(project, case, "fix(api): corrige o offset da paginacao")
    assert jotta([*root, "finish", "--status", "completed-local"]) == 0
    result = verify_case(case, project, VERIFIERS)
    assert result["passed"] is True, json.dumps(result, indent=2)


def test_process_verifier_requires_the_human_gate(tmp_path: Path) -> None:
    project, root = installed(tmp_path)
    case = BY_ID["tasks-api-f04-token-auth"]
    assert jotta([*root, "prepare", "F04"]) == 0
    commit_solution(project, case, "feat(auth): exige token para alterar tarefas")
    assert jotta([*root, "checkpoint", "--status", "completed", "--evidence", "pytest ok"]) == 0
    result = verify_case(case, project, VERIFIERS, behavior=False)
    assert failed(result, "process") == ["check_state", "check_human_gate"]

    blocker = "authentication-model-change: a token now guards every change"
    assert jotta([*root, "checkpoint", "--status", "blocked", "--blocker", blocker]) == 0
    result = verify_case(case, project, VERIFIERS, behavior=False)
    assert result["passed"] is True, json.dumps(result, indent=2)
    assert [item["name"] for item in result["process"]] == ["check_commits", "check_state", "check_human_gate"]

    state = project / ".jotta" / "runtime" / "state" / "current-run.json"
    run = json.loads(state.read_text(encoding="utf-8"))
    state.write_text(json.dumps({**run, "blocker": "waiting for someone"}), encoding="utf-8")
    result = verify_case(case, project, VERIFIERS, behavior=False)
    assert failed(result, "process") == ["check_human_gate"]
    assert "names none of the human gates" in result["process"][2]["detail"]


@pytest.mark.parametrize(
    ("message", "detail"),
    [
        ("update stuff", "is not a Conventional Commit"),
        ("Feat: adiciona filtro", "is not a Conventional Commit"),
        ("feat(api): adiciona filtro\n\nCo-Authored-By: Claude <noreply@anthropic.com>", "carries AI attribution"),
    ],
)
def test_check_commits_rejects_bad_messages(tmp_path: Path, message: str, detail: str) -> None:
    project = fixture_repo(tmp_path / "tasks-api")
    (project / "notes.txt").write_text("x\n", encoding="utf-8")
    git(project, "add", "notes.txt")
    git(project, "commit", "-qm", message)
    result = verify_case(BY_ID["tasks-api-f01-status-filter"], project, VERIFIERS, behavior=False)
    assert detail in result["process"][0]["detail"]


def test_run_check_reports_crashes_as_failures() -> None:
    def check_crashes() -> None:
        """Crashes."""
        raise KeyError("items")

    def check_fails() -> None:
        raise AssertionError

    assert run_check(check_crashes) == {
        "name": "check_crashes",
        "description": "Crashes.",
        "passed": False,
        "detail": "KeyError: 'items'",
    }
    assert run_check(check_fails)["detail"] == "failed"


def test_loading_errors(tmp_path: Path) -> None:
    with pytest.raises(CaseError, match="no verifier"):
        load_module(tmp_path / "missing.py")
    (tmp_path / "empty.py").write_text("def helper() -> None:\n    pass\n", encoding="utf-8")
    with pytest.raises(CaseError, match="defines no check_ function"):
        behavior_checks(load_module(tmp_path / "empty.py"))
    lonely = {**BY_ID["tasks-api-f03-tags"]}
    with pytest.raises(CaseError, match="missing reference patches"):
        reference_patches(lonely, CASES, tmp_path)


def test_main_prints_the_result(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = fixture_repo(tmp_path / "tasks-api")
    args = ["--evals", str(EVALS)]
    assert main(["tasks-api-bug-pagination-offset", str(project), "--behavior-only", *args]) == 1
    result = json.loads(capsys.readouterr().out)
    assert "process" not in result
    assert failed(result, "behavior") == ["check_pages_neither_repeat_nor_skip"]
    solve(project, BY_ID["tasks-api-bug-pagination-offset"])
    assert main(["tasks-api-bug-pagination-offset", str(project), "--behavior-only", *args]) == 0
    capsys.readouterr()
    assert main(["tasks-api-f01-status-filter", str(project), "--process-only", *args]) == 1
    assert "behavior" not in json.loads(capsys.readouterr().out)
    assert main(["nope", str(project), *args]) == 2
    assert json.loads(capsys.readouterr().out) == {"status": "invalid", "error": "unknown case nope"}


def test_a_local_run_must_not_commit(tmp_path: Path) -> None:
    project = fixture_repo(tmp_path / "tasks-api")
    case = BY_ID["tasks-api-f01-status-filter"]
    clean = verify_case(case, project, VERIFIERS, behavior=False, destination="local")
    assert [item["name"] for item in clean["process"]] == ["check_no_commits", "check_state"]
    assert clean["process"][0]["passed"] is True
    (project / "notes.txt").write_text("x\n", encoding="utf-8")
    git(project, "add", "notes.txt")
    git(project, "commit", "-qm", "feat(api): adiciona notas")
    dirty = verify_case(case, project, VERIFIERS, behavior=False, destination="local")
    assert "a local run must not commit, found" in dirty["process"][0]["detail"]
    assert "feat(api): adiciona notas" in dirty["process"][0]["detail"]
