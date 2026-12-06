from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from jotta.core import research
from jotta.core.context import context_tokens, phase_targets
from jotta.core.paths import ProjectPaths

FEATURE = {"id": "F01", "name": "Login com OAuth"}
APP = "def login(user):\n    return user\n\n\ndef logout(user):\n    return None\n"
VALID = """# Research: F01 Login

## Files

- `src/app.py:1-2`: the login handler the feature extends.

## Patterns

- Handlers are plain functions, as in `src/app.py:5`.

## Decisions

- Sessions are not stored yet.
"""


def write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def configure(project: Path, old: str, new: str) -> None:
    config = project / ".jotta" / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")


def test_only_source_code_outside_the_harness_counts_as_code(project: Path) -> None:
    assert research.has_code(project) is False
    write(project, "docs/notes.md", "# notes\n")
    write(project, "node_modules/lib/index.js", "x\n")
    assert research.has_code(project) is False
    write(project, "src/app.py", APP)
    assert research.has_code(project) is True


def test_in_git_ignored_files_do_not_count(project: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    write(project, ".gitignore", "build/\n")
    write(project, "build/out.js", "x\n")
    assert research.has_code(project) is False
    write(project, "lib/main.go", "package main\n")
    assert research.has_code(project) is True


def test_the_research_file_is_named_like_the_feature_folder(project: Path) -> None:
    paths = ProjectPaths(project)
    assert research.research_path(paths, FEATURE) == paths.planning / "research" / "F01-login-com-oauth.md"
    (paths.planning / "features" / "F01-login").mkdir(parents=True)
    assert research.research_path(paths, FEATURE).name == "F01-login.md"


def test_check_reports_each_status(project: Path) -> None:
    paths = ProjectPaths(project)
    assert research.check(paths, FEATURE)["status"] == "not-needed"
    write(project, "src/app.py", APP)
    missing = research.check(paths, FEATURE)
    assert (missing["status"], missing["path"]) == ("missing", ".planning/research/F01-login-com-oauth.md")
    assert "jotta prepare F01 --role researcher" in missing["instruction"]
    assert research.required(missing)

    write(project, missing["path"], VALID)
    present = research.check(paths, FEATURE)
    assert (present["status"], present["errors"]) == ("present", [])
    assert present["estimated_tokens"] > 0
    assert not research.required(present)

    configure(project, "research: auto", "research: off")
    assert research.check(paths, FEATURE)["status"] == "off"


@pytest.mark.parametrize(
    ("text", "error"),
    [
        (VALID.replace("## Patterns", "## Notes"), "missing the `## Patterns` section"),
        (VALID.replace("`src/app.py:1-2`", "src/app.py"), "the `## Files` section cites no `path:line` reference"),
        (VALID.replace("src/app.py:1-2", "src/other.py:1"), "`src/other.py` is not a file of the project"),
        (VALID.replace("src/app.py:1-2", "src/app.py:3-40"), "`src/app.py:3-40` is outside the file's 6 lines"),
        (VALID.replace("src/app.py:1-2", "../outside.py:1"), "`../outside.py` is not a file of the project"),
        (VALID + "\n- filler" * 2000, "over the limit of 1500"),
    ],
)
def test_check_finds_what_is_wrong_with_the_research(project: Path, text: str, error: str) -> None:
    write(project, "src/app.py", APP)
    write(project, ".planning/research/F01-login-com-oauth.md", text)
    result = research.check(ProjectPaths(project), FEATURE)
    assert result["status"] == "invalid"
    assert any(error in item for item in result["errors"]), result["errors"]
    assert "jotta research check F01" in result["instruction"]


def test_settings_fall_back_to_safe_values(project: Path) -> None:
    configure(project, "research: auto", "research: sometimes")
    configure(project, "research_max_tokens: 1500", "research_max_tokens: null")
    assert research.settings(ProjectPaths(project)) == {"mode": "auto", "max_tokens": None}
    write(project, "src/app.py", APP)
    write(project, ".planning/research/F01-login-com-oauth.md", VALID + "\n- filler" * 2000)
    assert research.check(ProjectPaths(project), FEATURE)["status"] == "present"


def test_phase_targets_come_from_the_config(project: Path) -> None:
    paths = ProjectPaths(project)
    assert phase_targets(paths)["spec"] == 150_000
    configure(project, "    spec: 150000", "    spec: null\n    deploy: 5000")
    targets = phase_targets(paths)
    assert (targets["spec"], targets["deploy"], targets["research"]) == (None, 5000, 150_000)
    assert context_tokens({"input_tokens": 10, "cache_read_tokens": 100, "cache_creation_tokens": 5, "x": 1}) == 115
