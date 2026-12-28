from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from jotta.cli import build_parser

REPO = Path(__file__).resolve().parents[1]


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("doc_check", REPO / "scripts" / "doc_check.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["doc_check"] = module
    spec.loader.exec_module(module)
    return module


doc_check = load_script()
PARSER = build_parser()


def git_repo(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)


def messages(root: Path) -> list[str]:
    return [
        f"{problem.file}:{problem.line}: {problem.message}"
        for path in doc_check.tracked_markdown(root)
        for problem in doc_check.check_file(path, PARSER, root)
    ]


def test_the_repository_documentation_cites_only_what_exists(capsys: pytest.CaptureFixture[str]) -> None:
    assert doc_check.main([]) == 0, capsys.readouterr().out


def test_removing_a_referenced_file_fails_the_check(tmp_path: Path) -> None:
    git_repo(
        tmp_path,
        {
            "docs/index.md": "# Docs\n\nRead the [guide](./guide.md#setup) and `docs/guide.md`.\n",
            "docs/guide.md": "# Guide\n",
            "CHANGELOG.md": "Removed `docs/gone.md`.\n",
            "evals/fixtures/app/README.md": "See `src/app.py`.\n",
        },
    )
    assert messages(tmp_path) == []
    (tmp_path / "docs" / "guide.md").unlink()
    assert messages(tmp_path) == [
        "docs/index.md:3: link to a missing file: ./guide.md#setup",
        "docs/index.md:3: path that does not exist: docs/guide.md",
    ]


def test_a_url_of_this_repository_is_checked_like_a_link(tmp_path: Path) -> None:
    url = f"{doc_check.REPOSITORY}docs"
    git_repo(tmp_path, {"docs/a.md": f"[a]({url}/a.md#top) [gone]({url}/b.md) [web](https://example.com/b.md)\n"})
    assert messages(tmp_path) == [f"docs/a.md:1: link to a missing file: {url}/b.md"]


def test_the_pypi_page_has_no_relative_links() -> None:
    text = (REPO / "README.md").read_text(encoding="utf-8")
    assert re.findall(r"(?:\]\(|(?:href|src)=\")(?!https?:|#)[^)\"]*", text) == []


@pytest.mark.parametrize(
    ("command", "problem"),
    [
        ("jotta prepare F01 --profile lean --allow src/", None),
        ("jotta --root . eval harness --case 018 # one case", None),
        ("jotta learn approve L-1 --global --tags=python", None),
        ("jotta quality smoke | tail -5", None),
        ("jotta <command> --help", None),
        ("jotta prepare F01 --nope", "`jotta prepare` has no option --nope"),
        ("jotta learn aprove L-1", "`jotta learn` has no command aprove"),
        ("jotta lop", "`jotta` has no command lop"),
        ("jotta devcontainer init --network restricted --force --yes", "`jotta devcontainer init` has no option --yes"),
    ],
)
def test_commands_are_checked_against_the_cli(command: str, problem: str | None) -> None:
    assert doc_check.command_problems(command, PARSER) == ([problem] if problem else [])


def test_commands_are_read_from_code_spans_and_code_blocks(tmp_path: Path) -> None:
    git_repo(
        tmp_path,
        {
            "README.md": "Run `jotta stauts` or `git status`.\n\n```bash\n$ jotta loop --bogus\nnpm test\n```\n",
        },
    )
    assert messages(tmp_path) == [
        "README.md:1: `jotta` has no command stauts",
        "README.md:4: `jotta loop` has no option --bogus",
    ]


def test_paths_skip_placeholders_generated_files_and_user_code_in_templates(tmp_path: Path) -> None:
    template = tmp_path / "src" / "jotta" / "templates" / ".jotta" / "skills" / "x" / "SKILL.md"
    git_repo(
        tmp_path,
        {
            "src/jotta/templates/.jotta/workflows/change.md": "# Change\n",
            ".planning/local-notes/plan.md": "A local, untracked folder at the repository root.\n",
            template.relative_to(tmp_path).as_posix(): (
                "Edit `src/home.py`, read `.jotta/workflows/change.md`, `.jotta/workflows/gone.md` and"
                " `.planning/local-notes/`; commit plans go to `.planning/commit-plans/`.\n"
            ),
            "docs/a.md": (
                "Logs go to `.jotta/runtime/logs/`, specs to `.planning/features/<id>/spec.md`, see `docs/*.md`,"
                " and the installed `.jotta/workflows/change.md`; https links like [site](https://example.com) pass.\n"
            ),
        },
    )
    assert messages(tmp_path) == [
        "src/jotta/templates/.jotta/skills/x/SKILL.md:1: path that does not exist: .jotta/workflows/gone.md",
        "src/jotta/templates/.jotta/skills/x/SKILL.md:1: path that does not exist: .planning/local-notes/",
    ]
