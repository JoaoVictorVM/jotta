from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import pytest

from jotta.cli import main as jotta
from jotta.commands import evals as eval_command
from jotta.core.state import JSONDict
from jotta.evals import matrix
from jotta.evals.cases import CaseError, load_cases
from jotta.evals.runner import LocalSandbox, gates_fired, human_gates, prepare_workspace

REPO = Path(__file__).resolve().parents[1]
EVALS = REPO / "evals"
CASES = load_cases(EVALS / "cases")
BY_ID = {case["id"]: case for case in CASES}


def fake_result(case: JSONDict, model: str, profile: str, *, passed: bool, cost: float, gates: list[str]) -> JSONDict:
    return {
        "run_id": f"{case['id']}-{model}-{profile}",
        "case": case["id"],
        "agent": "claude",
        "model": model,
        "profile": profile,
        "passed": passed,
        "checks": {"behavior": {"passed": 3 if passed else 1, "total": 3}, "process": {"passed": 2, "total": 2}},
        "duration_seconds": 60.0 if profile == "lean" else 120.0,
        "timed_out": False,
        "retries": 0 if passed else 2,
        "gates": gates,
        "state": {"effective_profile": "strict" if gates else profile},
        "usage": {
            "totals": {
                "estimated_cost_usd": cost,
                "unpriced_messages": 0 if cost else 3,
                "input_tokens": 1000,
                "output_tokens": 100,
                "cache_read_tokens": 900,
                "cache_creation_tokens": 50,
            }
        },
    }


def fake_run(output: Path) -> matrix.RunCase:
    def run(
        case: JSONDict, cases: list[JSONDict], evals: Path, out: Path, sandbox: object, **options: object
    ) -> JSONDict:
        model, profile = str(options["model"]), str(options["profile"])
        assert out == output
        if case["id"] == "tasks-api-f05-stats" and model == "broken":
            raise CaseError(f"git apply failed in {output / 'run' / 'workspace'}")
        high = case["risk"] == "high"
        passed = profile == "strict" or not high
        gates = ["risk-elevation", "human-gate:authentication-model-change"] if high and profile == "lean" else []
        return fake_result(case, model, profile, passed=passed, cost=0.25 if model != "unpriced" else 0.0, gates=gates)

    return run


def test_run_matrix_runs_every_case_for_each_combination(tmp_path: Path) -> None:
    messages: list[str] = []
    selected = [BY_ID["tasks-api-f01-status-filter"], BY_ID["tasks-api-f04-token-auth"]]
    rows = matrix.run_matrix(
        selected,
        CASES,
        EVALS,
        tmp_path,
        LocalSandbox(),
        agent="claude",
        models=["m1"],
        profiles=["lean", "strict"],
        repeat=2,
        timeout=10,
        run=fake_run(tmp_path),
        progress=messages.append,
    )
    assert len(rows) == 8
    assert [(row["profile"], row["case"], row["repetition"]) for row in rows[:4]] == [
        ("lean", "tasks-api-f01-status-filter", 1),
        ("lean", "tasks-api-f01-status-filter", 2),
        ("lean", "tasks-api-f04-token-auth", 1),
        ("lean", "tasks-api-f04-token-auth", 2),
    ]
    assert messages[0] == "[1/8] tasks-api-f01-status-filter m1 lean #1: passed (60 s)"
    assert messages[2].endswith("failed (60 s)")

    summary = matrix.summarize(rows, repeat=2, created_at="2026-11-29T12:00:00Z")
    lean, strict = summary["combinations"]
    assert (lean["profile"], lean["runs"], lean["passed"], lean["success_rate"]) == ("lean", 4, 2, 0.5)
    assert lean["gates"] == {"human-gate:authentication-model-change": 2, "risk-elevation": 2}
    assert lean["retries"] == 4
    assert lean["mean_cost_usd"] == 0.25
    assert lean["total_cost_usd"] == 1.0
    assert lean["cost_complete"] is True
    assert lean["mean_tokens"] == 2000
    assert (strict["success_rate"], strict["mean_duration_seconds"], strict["gates"]) == (1.0, 120.0, {})
    assert summary["by_case"][1] == {
        "case": "tasks-api-f04-token-auth",
        "results": {
            "claude/m1/lean": {"passed": 0, "runs": 2, "spec_score": None, "review_score": None},
            "claude/m1/strict": {"passed": 2, "runs": 2, "spec_score": None, "review_score": None},
        },
    }
    assert (lean["mean_spec_score"], lean["mean_review_score"], lean["judge_cost_usd"]) == (None, None, 0.0)
    assert "## Judge scores" not in matrix.markdown(summary)
    assert summary["profiles"] == ["lean", "strict"]
    assert summary["cases"] == ["tasks-api-f01-status-filter", "tasks-api-f04-token-auth"]


def test_a_run_that_cannot_start_is_a_failed_row_without_local_paths(tmp_path: Path) -> None:
    rows = matrix.run_matrix(
        [BY_ID["tasks-api-f05-stats"]],
        CASES,
        EVALS,
        tmp_path,
        LocalSandbox(),
        agent="claude",
        models=["broken", "unpriced"],
        profiles=["lean"],
        repeat=1,
        timeout=10,
        run=fake_run(tmp_path),
    )
    assert str(tmp_path) not in rows[0]["error"]
    assert rows[0]["error"].startswith("git apply failed in <runs>")
    assert rows[0]["passed"] is False
    summary = matrix.summarize(rows, repeat=1, created_at="2026-11-29T12:00:00Z")
    broken, unpriced = summary["combinations"]
    assert broken["errors"] == 1
    assert unpriced["cost_complete"] is False
    text = matrix.markdown(summary)
    assert "## Runs that did not start" in text
    assert "$0.0000 (partial)" in text


def test_markdown_and_dated_folders(tmp_path: Path) -> None:
    rows = matrix.run_matrix(
        [BY_ID["tasks-api-f04-token-auth"]],
        CASES,
        EVALS,
        tmp_path,
        LocalSandbox(),
        agent="claude",
        models=["m1"],
        profiles=["lean", "strict"],
        repeat=1,
        timeout=10,
        run=fake_run(tmp_path),
    )
    summary = matrix.summarize(rows, repeat=1, created_at="2026-11-29T12:00:00Z")
    text = matrix.markdown(summary)
    assert text.startswith("# Eval results, 2026-11-29\n")
    assert "| claude | m1 | lean | auto | 0/1 | 0% | $0.2500 | 60 s | 2000 | 2 | " in text
    assert "human-gate:authentication-model-change (1), risk-elevation (1)" in text
    assert "| claude | m1 | strict | auto | 1/1 | 100% | $0.2500 | 120 s | 2000 | 0 | none |" in text
    assert "| tasks-api-f04-token-auth | 0/1 | 1/1 |" in text
    first = matrix.write_results(summary, tmp_path / "results")
    second = matrix.write_results(summary, tmp_path / "results")
    assert (first.name, second.name) == ("2026-11-29", "2026-11-29-2")
    assert json.loads((first / "summary.json").read_text(encoding="utf-8")) == summary
    assert (second / "summary.md").read_text(encoding="utf-8") == text
    with pytest.raises(CaseError, match="ran nothing"):
        matrix.summarize([], repeat=1)


def test_the_cost_limit_stops_new_runs(tmp_path: Path) -> None:
    messages: list[str] = []
    selected = [BY_ID["tasks-api-f01-status-filter"], BY_ID["tasks-api-f04-token-auth"]]
    options: JSONDict = {
        "agent": "claude",
        "models": ["m1"],
        "profiles": ["lean", "strict"],
        "repeat": 1,
        "timeout": 10,
        "run": fake_run(tmp_path),
    }
    rows = matrix.run_matrix(
        selected, CASES, EVALS, tmp_path, LocalSandbox(), progress=messages.append, max_cost=0.6, **options
    )
    assert len(rows) == 3
    assert messages[-1] == "stopped after 3 of 4 runs: the cost limit of $0.60 was reached"
    planned = matrix.planned_runs(selected=2, models=1, profiles=2, repeat=1)
    summary = matrix.summarize(rows, repeat=1, created_at="2026-11-29T12:00:00Z", planned=planned, max_cost=0.6)
    assert (summary["planned_runs"], summary["max_cost_usd"], summary["total_cost_usd"]) == (4, 0.6, 0.75)
    assert summary["stopped"] == "cost-limit"
    assert (
        "The matrix stopped after 3 of 4 runs: the cost limit of $0.60 was reached. The runs cost $0.7500."
        in matrix.markdown(summary)
    )

    rows[0]["judge_cost_usd"] = 0.1
    assert matrix.spent(rows) == pytest.approx(0.85)
    everything = matrix.run_matrix(selected, CASES, EVALS, tmp_path, LocalSandbox(), max_cost=5.0, **options)
    summary = matrix.summarize(everything, repeat=1, planned=4, max_cost=5.0)
    assert (len(everything), summary["stopped"]) == (4, None)
    assert "cost limit" not in matrix.markdown(summary)
    unlimited = matrix.summarize(everything, repeat=1)
    assert (unlimited["planned_runs"], unlimited["max_cost_usd"], unlimited["stopped"]) == (4, None, None)

    messages.clear()
    unpriced = matrix.run_matrix(
        selected,
        CASES,
        EVALS,
        tmp_path,
        LocalSandbox(),
        progress=messages.append,
        max_cost=5.0,
        **{**options, "models": ["unpriced"]},
    )
    assert len(unpriced) == 1
    assert (
        messages[-1] == "stopped after 1 of 4 runs: a model has no price, so the cost limit of $5.00 cannot be enforced"
    )
    summary = matrix.summarize(unpriced, repeat=1, planned=4, max_cost=5.0)
    assert summary["stopped"] == "unpriced-model"
    assert "a model has no price" in matrix.markdown(summary)


def test_gates_fired_reads_the_final_state(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    prepare_workspace(BY_ID["tasks-api-f01-status-filter"], CASES, EVALS, workspace, "lean")
    gates = human_gates(workspace)
    assert "authentication-model-change" in gates
    assert human_gates(tmp_path) == []
    blocked = {"run_status": "blocked", "requested_profile": "lean", "effective_profile": "strict"}
    assert gates_fired({**blocked, "blocker": "authentication-model-change: token"}, gates, False) == [
        "risk-elevation",
        "human-gate:authentication-model-change",
    ]
    assert gates_fired({**blocked, "blocker": {"status": "blocked"}}, gates, True) == [
        "risk-elevation",
        "budget",
        "timeout",
    ]
    assert (
        gates_fired({"run_status": "running", "requested_profile": "lean", "effective_profile": "lean"}, gates, False)
        == []
    )


def namespace(**overrides: object) -> argparse.Namespace:
    defaults = {
        "evals": str(EVALS),
        "pricing": None,
        "repeat": 1,
        "case": None,
        "image": "img",
        "output": None,
        "results": None,
        "agent": "claude",
        "model": ["m1"],
        "profile": None,
        "timeout": 10.0,
        "judge_model": None,
        "judge_agent": "claude",
        "max_cost": None,
    }
    return argparse.Namespace(**{**defaults, **overrides})


def test_eval_matrix_command_rejects_invalid_requests(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: "docker")
    for overrides, message in (
        ({"pricing": "missing.json"}, "no pricing file"),
        ({"repeat": 0}, "--repeat must be at least 1"),
        ({"case": ["nope"]}, "unknown cases nope"),
        ({"max_cost": 0.0}, "--max-cost must be more than zero"),
        ({"max_cost": 5.0}, "--max-cost needs --pricing"),
    ):
        assert eval_command.matrix(namespace(**overrides)) == 2
        assert message in capsys.readouterr().out
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert eval_command.matrix(namespace()) == 2
    assert "docker is not installed" in capsys.readouterr().out


def test_eval_matrix_command_writes_the_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: "docker")
    real = matrix.run_matrix
    seen: dict[str, object] = {}

    def run_matrix(selected: list[JSONDict], *args: object, **options: object) -> list[JSONDict]:
        seen.update(options, selected=[case["id"] for case in selected])
        return real(selected, *args, **{**options, "run": fake_run(tmp_path / "runs")})  # type: ignore[arg-type]

    monkeypatch.setattr(matrix, "run_matrix", run_matrix)
    pricing = tmp_path / "pricing.json"
    pricing.write_text('{"models": {}}', encoding="utf-8")
    code = jotta(
        [
            "eval",
            "matrix",
            "--model",
            "m1",
            "--model",
            "m1",
            "--case",
            "tasks-api-f04-token-auth",
            "--image",
            "img",
            "--evals",
            str(EVALS),
            "--output",
            str(tmp_path / "runs"),
            "--results",
            str(tmp_path / "results"),
            "--pricing",
            str(pricing),
            "--max-cost",
            "0.3",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "| claude | m1 | lean | auto | 0/1 |" in out
    assert seen["max_cost"] == 0.3
    assert seen["models"] == ["m1"]
    assert seen["profiles"] == ["lean", "strict"]
    assert seen["selected"] == ["tasks-api-f04-token-auth"]
    [folder] = (tmp_path / "results").iterdir()
    data = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert (data["repeat"], data["planned_runs"], data["max_cost_usd"], data["stopped"]) == (1, 2, 0.3, None)
    assert (folder / "summary.md").is_file()
