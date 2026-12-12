from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

from jotta.cli import main
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict
from jotta.quality.maintainability import also_required, doctor_warnings, suggest

PYTHON = f'"{sys.executable}"'
PASSING = f'{PYTHON} -c "print(1)"'
FAILING = f'{PYTHON} -c "import sys; sys.exit(1)"'
PRD = """# PRD

| ID | Feature | Priority | Dependencies |
|---|---|---|---|
| F03 | Tela inicial | 1 | none |
"""


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def gates_path(project: Path) -> Path:
    return project / ".jotta" / "sensors" / "computational" / "gates.json"


def gates(project: Path) -> JSONDict:
    data: JSONDict = json.loads(gates_path(project).read_text(encoding="utf-8"))
    return data


def update_gates(project: Path, **sections: object) -> None:
    data = gates(project)
    for key, value in sections.items():
        data[key] = {**data[key], **value} if isinstance(value, dict) else value
    gates_path(project).write_text(json.dumps(data), encoding="utf-8")


def cli(project: Path, capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, JSONDict]:
    code = main(["--root", str(project), *args])
    out = capsys.readouterr().out
    return code, json.loads(out[out.index("{") :]) if "{" in out else {}


def test_python_gates_follow_the_tools_the_project_uses(tmp_path: Path) -> None:
    write(tmp_path, {"pyproject.toml": "[project]\nname = 'app'\n", "uv.lock": ""})
    assert suggest(tmp_path) == []
    write(
        tmp_path,
        {
            "pyproject.toml": (
                "[project]\nname = 'app'\n[dependency-groups]\n"
                "dev = ['pytest', 'pytest-cov', 'mutmut', 'import-linter']\n"
                "[tool.importlinter]\nroot_package = 'app'\n"
            )
        },
    )
    assert [(item["kind"], item["command"]) for item in suggest(tmp_path, 90)] == [
        ("coverage", "uv run pytest -q --cov --cov-fail-under=90"),
        ("mutation", "uv run mutmut run"),
        ("architecture", "uv run lint-imports"),
    ]
    other = tmp_path / "pip"
    write(other, {"requirements-dev.txt": "pytest\ncoverage\n", ".importlinter": "[importlinter]\n"})
    assert [item["command"] for item in suggest(other)] == [
        "python -m coverage run -m pytest -q && python -m coverage report --fail-under=80",
        "lint-imports",
    ]


def test_node_gates_follow_the_tools_the_project_uses(tmp_path: Path) -> None:
    package = {
        "packageManager": "pnpm@9.0.0",
        "devDependencies": {"vitest": "1", "@vitest/coverage-v8": "1", "@stryker-mutator/core": "8"},
    }
    write(tmp_path, {"package.json": json.dumps(package)})
    assert [item["command"] for item in suggest(tmp_path)] == [
        "pnpm exec vitest run --coverage",
        "pnpm exec stryker run",
    ]
    package["devDependencies"] = {"jest": "29", "dependency-cruiser": "16"}
    write(tmp_path, {"package.json": json.dumps(package)})
    assert [item["tool"] for item in suggest(tmp_path)] == ["jest"], "dependency-cruiser needs its config"
    write(tmp_path, {".dependency-cruiser.cjs": "module.exports = {}\n"})
    assert suggest(tmp_path)[-1]["command"] == "pnpm exec depcruise --config .dependency-cruiser.cjs ."
    package["scripts"] = {"coverage": "c8 node --test"}
    write(tmp_path, {"package.json": json.dumps(package)})
    assert suggest(tmp_path)[0]["command"] == "pnpm run coverage"
    del package["packageManager"]
    write(tmp_path, {"package.json": json.dumps(package), "yarn.lock": ""})
    assert suggest(tmp_path)[0]["command"] == "yarn coverage"


def test_detect_stack_fills_the_profile_only_when_asked_and_free(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(project, {"pyproject.toml": "[project]\nname = 'app'\n[tool.pytest.ini_options]\n# pytest-cov\n"})
    code, result = cli(project, capsys, "detect-stack")
    assert code == 0 and "maintainability" not in result and gates(project)["profiles"]["maintainability"] == []
    code, result = cli(project, capsys, "detect-stack", "--maintainability", "--dry-run")
    assert result["maintainability"]["status"] == "filled"
    assert gates(project)["profiles"]["maintainability"] == []
    cli(project, capsys, "detect-stack", "--maintainability")
    assert gates(project)["profiles"]["maintainability"] == ["python -m pytest -q --cov --cov-fail-under=80"]

    update_gates(project, maintainability={"coverage_min": 95})
    assert cli(project, capsys, "detect-stack", "--maintainability")[1]["maintainability"]["status"] == "filled"
    assert gates(project)["profiles"]["maintainability"] == ["python -m pytest -q --cov --cov-fail-under=95"]
    update_gates(project, profiles={"maintainability": ["make coverage"]})
    assert cli(project, capsys, "detect-stack", "--maintainability")[1]["maintainability"]["status"] == "kept"
    assert gates(project)["profiles"]["maintainability"] == ["make coverage"]


def test_doctor_warns_about_a_required_profile_without_commands(project: Path) -> None:
    paths = ProjectPaths(project)
    assert doctor_warnings(paths) == []
    update_gates(project, completion={"also_required": {"strict": ["maintainability", "security"]}})
    assert doctor_warnings(paths) == [
        "strict requires the quality profile maintainability, which has no commands;"
        " run `jotta detect-stack --maintainability`",
        "strict requires the quality profile security, which gates.json does not define",
    ]
    assert also_required({"completion": {"also_required": {"strict": [], "lean": "x"}}}) == {}


def prepared(project: Path, capsys: pytest.CaptureFixture[str], profile: str) -> None:
    (project / ".planning" / "PRD.md").write_text(PRD, encoding="utf-8")
    update_gates(project, prepare={"require_green_smoke": False})
    assert cli(project, capsys, "sync-tasks")[0] == 0
    assert cli(project, capsys, "prepare", "F03", "--profile", profile)[0] == 0


def stop(monkeypatch: pytest.MonkeyPatch, project: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    payload = {"hook_event_name": "Stop", "stop_hook_active": False, "cwd": str(project)}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    code = main(["hook", "stop"])
    return code, capsys.readouterr().err


def test_strict_can_require_the_maintainability_gates(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    update_gates(
        project,
        profiles={"smoke": [PASSING], "feature": [PASSING], "maintainability": [FAILING]},
        completion={"also_required": {"strict": ["maintainability"]}},
    )
    prepared(project, capsys, "strict")
    cli(project, capsys, "quality", "feature")
    code, message = stop(monkeypatch, project, capsys)
    assert code == 2 and "has no `maintainability` quality receipt" in message
    assert "Run `jotta quality maintainability`" in message

    cli(project, capsys, "quality", "maintainability")
    code, message = stop(monkeypatch, project, capsys)
    assert code == 2 and "`maintainability` quality receipt with status `failed`" in message

    update_gates(project, profiles={"maintainability": [PASSING]})
    cli(project, capsys, "quality", "maintainability")
    assert stop(monkeypatch, project, capsys)[0] == 0


def test_the_extra_gates_apply_only_to_the_run_profiles_that_list_them(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    update_gates(
        project,
        profiles={"smoke": [PASSING], "maintainability": [FAILING]},
        completion={"also_required": {"strict": ["maintainability"]}},
    )
    prepared(project, capsys, "lean")
    cli(project, capsys, "quality", "smoke")
    assert stop(monkeypatch, project, capsys)[0] == 0


def test_a_run_profile_with_only_extra_gates_requires_them(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    update_gates(
        project,
        profiles={"maintainability": [PASSING]},
        completion={"profiles": {"strict": None}, "also_required": {"strict": ["maintainability"]}},
    )
    prepared(project, capsys, "strict")
    assert stop(monkeypatch, project, capsys)[0] == 2
    cli(project, capsys, "quality", "maintainability")
    assert stop(monkeypatch, project, capsys)[0] == 0
