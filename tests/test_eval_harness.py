from __future__ import annotations

import json
from pathlib import Path

import pytest

from jotta.cli import main
from jotta.core.paths import templates_root
from jotta.evals.cases import CaseError
from jotta.evals.harness import executable_links, harness_cases, run_harness_case, select

REPO = Path(__file__).resolve().parents[1]
EVALS = REPO / "evals"
HARNESS = EVALS / "harness"
MARKDOWN = templates_root() / ".jotta" / "evals" / "cases"
CASES = harness_cases(HARNESS)


@pytest.mark.parametrize("path", CASES, ids=[path.stem for path in CASES])
def test_the_executable_harness_case_passes(path: Path) -> None:
    result = run_harness_case(path)
    failed = [item for item in result["checks"] if not item["passed"]]
    assert not failed, json.dumps(failed, indent=2)
    assert all(item["description"] for item in result["checks"])


def test_most_markdown_cases_are_executable() -> None:
    links = executable_links(MARKDOWN)
    markdown = sorted(path.name for path in MARKDOWN.glob("*.md"))
    assert len(links) > len(markdown) / 2
    assert sorted(links.values()) == sorted(f"evals/harness/{path.name}" for path in CASES)
    for name, target in links.items():
        assert Path(target).stem == Path(name).stem, name
        assert (REPO / target).is_file(), target


def test_select_and_its_errors() -> None:
    assert [path.name[:3] for path in select(HARNESS, ["1", "018", "1"])] == ["001", "018"]
    assert select(HARNESS, None) == CASES
    with pytest.raises(CaseError, match="no executable harness case 003"):
        select(HARNESS, ["003"])


def test_a_failing_case_reports_its_checks(tmp_path: Path) -> None:
    case = tmp_path / "900-demo.py"
    case.write_text(
        "from pathlib import Path\n\n\n"
        "def check_gets_an_empty_folder(folder: Path) -> None:\n"
        '    """Each check receives an empty folder."""\n'
        "    assert list(folder.iterdir()) == []\n\n\n"
        "def check_fails(folder: Path) -> None:\n"
        '    """Fails."""\n'
        '    assert False, "broken"\n',
        encoding="utf-8",
    )
    (tmp_path / "helper.py").write_text("", encoding="utf-8")
    assert harness_cases(tmp_path) == [case]
    result = run_harness_case(case)
    assert result["passed"] is False
    assert [(item["name"], item["passed"], item["detail"]) for item in result["checks"]] == [
        ("check_gets_an_empty_folder", True, None),
        ("check_fails", False, "broken"),
    ]


def test_markdown_without_front_matter_names_no_executable(tmp_path: Path) -> None:
    (tmp_path / "001-a.md").write_text("# Case\n", encoding="utf-8")
    (tmp_path / "002-b.md").write_text("---\nother: x\n---\n# Case\n", encoding="utf-8")
    (tmp_path / "003-c.md").write_text("---\nexecutable: evals/harness/003-c.py\n---\n", encoding="utf-8")
    assert executable_links(tmp_path) == {"003-c.md": "evals/harness/003-c.py"}


def test_eval_harness_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["eval", "harness", "--case", "001", "--evals", str(EVALS)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["passed"] is True
    assert [case["case"] for case in out["cases"]] == ["001-dependency-order"]
    assert main(["eval", "harness", "--case", "003", "--evals", str(EVALS)]) == 2
    assert "no executable harness case 003" in capsys.readouterr().out
    (tmp_path / "harness").mkdir()
    assert main(["eval", "harness", "--evals", str(tmp_path)]) == 2
    assert "no executable harness cases" in capsys.readouterr().out
    (tmp_path / "harness" / "900-demo.py").write_text(
        'def check_fails(folder):\n    """Fails."""\n    raise AssertionError("broken")\n', encoding="utf-8"
    )
    assert main(["eval", "harness", "--evals", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out)["passed"] is False
    assert "900-demo: failed check_fails" in captured.err
