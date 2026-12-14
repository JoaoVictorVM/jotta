from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[1]
CHANGELOG = """# Changelog

## Unreleased

- Something new.

## 0.6.0 - 2026-12-20

- Ships the plugins.
- Publishes on PyPI.

## 0.5.0

- Older.
"""


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release", REPO / "scripts" / "release.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["release"] = module
    spec.loader.exec_module(module)
    return module


release = load_script()


def repository(root: Path, version: str, changelog: str = CHANGELOG) -> Path:
    (root / "src" / "jotta").mkdir(parents=True)
    (root / "src" / "jotta" / "__init__.py").write_text(f'"""Jotta."""\n\n__version__ = "{version}"\n', "utf-8")
    (root / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
    return root


def run(root: Path, capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = release.main(list(args), root=root)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_a_matching_tag_passes_and_prints_its_notes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = repository(tmp_path, "0.6.0")
    assert run(root, capsys, "check", "v0.6.0") == (0, "RELEASE OK: 0.6.0\n", "")
    code, notes, _ = run(root, capsys, "notes", "v0.6.0")
    assert (code, notes) == (0, "- Ships the plugins.\n- Publishes on PyPI.\n")
    assert release.changelog_section("0.5.0", root) == "- Older.\n"


@pytest.mark.parametrize(
    ("version", "tag", "reason"),
    [
        ("0.6.0", "v0.6.1", "does not match the package version 0.6.0"),
        ("0.6.0", "0.6.0", "does not start with v"),
        ("0.6.0.dev0", "v0.6.0.dev0", "is not a final MAJOR.MINOR.PATCH version"),
        ("0.7.0", "v0.7.0", "has no section `## 0.7.0`; rename `## Unreleased` first"),
    ],
)
def test_a_tag_that_cannot_be_released_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], version: str, tag: str, reason: str
) -> None:
    root = repository(tmp_path, version)
    code, out, err = run(root, capsys, "check", tag)
    assert (code, out) == (1, "") and reason in err and err.startswith("RELEASE FAILED: ")


def test_an_empty_section_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = repository(tmp_path, "0.6.0", "# Changelog\n\n## 0.6.0\n\n## 0.5.0\n\n- Older.\n")
    code, _, err = run(root, capsys, "check", "v0.6.0")
    assert code == 1 and "is empty" in err


def test_the_heading_must_name_the_exact_version(tmp_path: Path) -> None:
    root = repository(tmp_path, "0.6.0", "# Changelog\n\n## 0.6.0rc1\n\n- Candidate.\n")
    with pytest.raises(release.ReleaseError):
        release.changelog_section("0.6.0", root)


def test_the_repository_version_is_read() -> None:
    from jotta import __version__

    assert release.package_version() == __version__
