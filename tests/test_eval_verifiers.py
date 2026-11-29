from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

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
    assert main(["nope", str(project), *args]) == 2
    assert json.loads(capsys.readouterr().out) == {"status": "invalid", "error": "unknown case nope"}
