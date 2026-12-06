from __future__ import annotations

import json
from pathlib import Path

import pytest

from jotta.cli import main
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, load_json
from jotta.evals import matrix
from jotta.evals.runner import RESEARCH_KEY, stage_usage
from jotta.telemetry.usage import load_periods

APP = "def login(user):\n    return user\n"
RESEARCH = """# Research: F03 Tela inicial

## Files

- `src/app.py:1-2`: the only handler.

## Patterns

- Plain functions, as in `src/app.py:1`.

## Decisions

- Nothing is stored.
"""


def jotta(project: Path, capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, JSONDict]:
    code = main(["--root", str(project), *args])
    out = capsys.readouterr().out
    return code, json.loads(out[out.index("{") :]) if "{" in out else {}


@pytest.fixture
def coded(project: Path) -> Path:
    """The template project with its tasks synchronized and some code, so the research phase applies."""
    assert main(["--root", str(project), "sync-tasks"]) == 0
    (project / "src").mkdir()
    (project / "src" / "app.py").write_text(APP, encoding="utf-8")
    return project


def packet(project: Path, name: str) -> JSONDict:
    return load_json(project / ".jotta" / "runtime" / "context" / name, {})


def test_a_lean_spec_waits_for_the_research(coded: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, result = jotta(coded, capsys, "prepare", "F03", "--role", "spec-author")
    assert (code, result["status"], result["research"]["status"]) == (1, "blocked", "missing")
    assert result["research"]["path"] == ".planning/research/F03-tela-inicial.md"
    assert not (coded / ".jotta" / "runtime" / "context" / "f03-spec-author.json").exists()

    code, result = jotta(coded, capsys, "prepare", "F03", "--role", "researcher")
    assert (code, result["research"]["status"]) == (0, "missing")
    researcher = packet(coded, "f03-researcher.json")
    assert researcher["context_target"] == {"stage": "research", "tokens": 150_000}
    assert researcher["model_route"]["task"] == "spec-writer"
    assert load_periods(ProjectPaths(coded))[-1]["stage"] == "research"

    research = coded / ".planning" / "research" / "F03-tela-inicial.md"
    research.parent.mkdir(parents=True)
    research.write_text(RESEARCH.replace("src/app.py:1-2", "src/app.py:1-9"), encoding="utf-8")
    code, result = jotta(coded, capsys, "research", "check", "F03")
    assert (code, result["status"]) == (1, "invalid")
    assert jotta(coded, capsys, "prepare", "F03", "--role", "spec-author")[1]["research"]["status"] == "invalid"

    research.write_text(RESEARCH, encoding="utf-8")
    code, result = jotta(coded, capsys, "research", "check", "F03")
    assert (code, result["task"], result["status"]) == (0, "F03", "present")
    code, result = jotta(coded, capsys, "prepare", "F03", "--role", "spec-author")
    assert (code, result["research"]["status"]) == (0, "present")
    spec = packet(coded, "f03-spec-author.json")
    assert (spec["research"]["path"], spec["context_target"]["stage"]) == (
        ".planning/research/F03-tela-inicial.md",
        "spec",
    )
    assert packet(coded, "f03-spec-author.json")["context_target"]["tokens"] == 150_000


def test_only_a_lean_spec_in_a_project_with_code_waits(
    project: Path, coded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert jotta(coded, capsys, "prepare", "F03", "--role", "spec-author", "--profile", "strict")[0] == 0
    code, result = jotta(coded, capsys, "prepare", "F03")
    assert (code, result["research"]["status"]) == (0, "missing")
    config = coded / ".jotta" / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("research: auto", "research: off"), encoding="utf-8")
    assert jotta(coded, capsys, "prepare", "F03", "--role", "spec-author")[1]["research"]["status"] == "off"


def test_a_project_without_code_needs_no_research(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--root", str(project), "sync-tasks"]) == 0
    capsys.readouterr()
    code, result = jotta(project, capsys, "prepare", "F03", "--role", "spec-author")
    assert (code, result["research"]["status"]) == (0, "not-needed")
    code, result = jotta(project, capsys, "research", "check", "F03")
    assert (code, result["status"]) == (0, "not-needed")
    code, result = jotta(project, capsys, "research", "check", "F99")
    assert (code, result) == (2, {"status": "invalid", "error": "unknown feature F99"})


def test_stage_usage_sums_each_stage_against_its_target() -> None:
    def totals(input_tokens: int, cost: float) -> JSONDict:
        return {"input_tokens": input_tokens, "cache_read_tokens": 1000, "estimated_cost_usd": cost}

    by_task_stage = {
        "F01": {"research": totals(9_000, 0.1), "spec": totals(200_000, 0.5)},
        "F02": {"spec": totals(4_000, 0.2)},
    }
    stages = stage_usage(by_task_stage, {"research": 150_000, "spec": 150_000})
    assert stages == {
        "research": {
            "tokens": 10_000,
            "estimated_cost_usd": 0.1,
            "tasks": 1,
            "over_target": 0,
            "target_per_task": 150_000,
        },
        "spec": {
            "tokens": 206_000,
            "estimated_cost_usd": 0.7,
            "tasks": 2,
            "over_target": 1,
            "target_per_task": 150_000,
        },
    }


def test_the_eval_workspace_sets_only_the_planning_research_key() -> None:
    text = (
        "planning:\n  research: auto\n  research_max_tokens: 1500\ncontext:\n  phase_targets:\n    research: 150000\n"
    )
    changed = RESEARCH_KEY.sub(r"\g<1>off", text)
    assert "  research: off\n" in changed
    assert "    research: 150000\n" in changed


def test_the_matrix_compares_research_modes_by_stage() -> None:
    def row(research: str, research_tokens: int, spec_tokens: int, cost: float) -> JSONDict:
        base = matrix.error_row({"id": "case-1"}, "claude", "m1", "lean", 1, "", research)
        stage_tokens = {"spec": spec_tokens, **({"research": research_tokens} if research_tokens else {})}
        return {
            **base,
            "passed": True,
            "error": None,
            "estimated_cost_usd": cost,
            "stage_tokens": stage_tokens,
            "stage_cost_usd": {stage: tokens / 1_000_000 for stage, tokens in stage_tokens.items()},
        }

    rows = [row("auto", 20_000, 60_000, 0.5), row("off", 0, 140_000, 0.8)]
    summary = matrix.summarize(rows, repeat=1)
    assert summary["research_modes"] == ["auto", "off"]
    auto, off = summary["combinations"]
    assert (auto["research"], auto["mean_stage_tokens"]) == ("auto", {"research": 20_000.0, "spec": 60_000.0})
    assert (off["research"], off["mean_stage_tokens"]) == ("off", {"spec": 140_000.0})
    assert list(summary["by_case"][0]["results"]) == ["claude/m1/lean", "claude/m1/lean/research-off"]
    text = matrix.markdown(summary)
    assert "| claude | m1 | lean | off | 1/1 |" in text
    assert "| Combination | research | spec |" in text
    assert "| m1 lean | 20,000 ($0.0200) | 60,000 ($0.0600) |" in text
    assert "| m1 lean research off | 0 ($0.0000) | 140,000 ($0.1400) |" in text
    assert matrix.planned_runs(selected=2, models=1, profiles=1, repeat=1, research_modes=2) == 4
