from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from jotta.adapters.claude import missing_hooks, mode, set_mode
from jotta.cli import main
from jotta.commands.doctor import run as doctor
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict

REPO = Path(__file__).resolve().parents[1]
FORCE_PUSH = {"tool_name": "Bash", "tool_input": {"command": "git push --force origin main"}}


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_plugin", REPO / "scripts" / "build_plugin.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["build_plugin"] = module
    spec.loader.exec_module(module)
    return module


build_plugin = load_script()


def cli(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, JSONDict]:
    code = main(list(args))
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip().startswith("{") else {}


def settings(project: Path) -> JSONDict:
    data: JSONDict = json.loads((project / ".claude" / "settings.json").read_text(encoding="utf-8"))
    return data


def hook(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], cwd: Path, *flags: str
) -> tuple[int, str]:
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({**FORCE_PUSH, "cwd": str(cwd)})))
    code = main(["hook", "pre-tool-use", *flags])
    return code, capsys.readouterr().err


def test_the_mode_is_read_and_written_in_config_yaml(project: Path) -> None:
    paths = ProjectPaths(project)
    config = paths.harness / "config.yaml"
    assert mode(paths) == "project"
    set_mode(paths, "plugin")
    assert mode(paths) == "plugin" and "  claude: plugin\n" in config.read_text(encoding="utf-8")
    assert "# project writes" in config.read_text(encoding="utf-8"), "the comment is kept"

    config.write_text("version: 0.5\nadapters:\n  codex: x\nother: 1\n", encoding="utf-8")
    set_mode(paths, "plugin")
    assert config.read_text(encoding="utf-8") == "version: 0.5\nadapters:\n  claude: plugin\n  codex: x\nother: 1\n"
    config.write_text("version: 0.5\n", encoding="utf-8")
    set_mode(paths, "plugin")
    assert mode(paths) == "plugin"
    with pytest.raises(ValueError):
        set_mode(paths, "global")


def test_plugin_mode_leaves_only_the_permission_rules(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = str(project)
    cli(capsys, "--root", root, "adapter", "claude")
    user_hook = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo mine"}]}
    data = settings(project)
    data["hooks"]["PreToolUse"].append(user_hook)
    (project / ".claude" / "settings.json").write_text(json.dumps(data), encoding="utf-8")
    (project / ".claude" / "agents" / "mine.md").write_text("# my agent\n", encoding="utf-8")

    code, result = cli(capsys, "--root", root, "adapter", "claude", "--mode", "plugin")
    assert (code, result["status"], result["mode"]) == (0, "configured", "plugin")
    assert ".claude/agents/reviewer.md" in result["removed"]
    assert ".claude/skills/prd-writer/SKILL.md" in result["removed"]
    data = settings(project)
    assert data["hooks"] == {"PreToolUse": [user_hook]}, "only the Jotta hooks are removed"
    assert data["permissions"], "the permission rules stay"
    assert [path.name for path in (project / ".claude" / "agents").iterdir()] == ["mine.md"]
    assert not (project / ".claude" / "skills").exists()
    assert mode(ProjectPaths(project)) == "plugin"
    assert missing_hooks(ProjectPaths(project)) == []
    assert cli(capsys, "--root", root, "adapter", "claude")[1]["written"] == []

    code, result = cli(capsys, "--root", root, "adapter", "claude", "--mode", "project")
    assert code == 0 and mode(ProjectPaths(project)) == "project"
    assert (project / ".claude" / "skills" / "prd-writer" / "SKILL.md").is_file()


def test_the_dry_run_and_other_agents_do_not_change_the_mode(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = str(project)
    code, result = cli(capsys, "--root", root, "adapter", "claude", "--mode", "plugin", "--dry-run")
    assert code == 0 and result["status"] == "dry-run" and mode(ProjectPaths(project)) == "project"
    code, result = cli(capsys, "--root", root, "adapter", "opencode", "--mode", "plugin")
    assert (code, result["status"]) == (2, "blocked")


def test_plugin_hooks_answer_only_in_plugin_mode(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert hook(monkeypatch, capsys, project, "--plugin") == (0, "")
    assert hook(monkeypatch, capsys, project)[0] == 2
    set_mode(ProjectPaths(project), "plugin")
    code, message = hook(monkeypatch, capsys, project, "--plugin")
    assert code == 2 and "force-push" in message
    empty = tmp_path / "elsewhere"
    empty.mkdir()
    assert hook(monkeypatch, capsys, empty, "--plugin") == (0, ""), "no harness, no answer"


def test_install_can_hand_claude_code_to_the_plugin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "app"
    target.mkdir()
    code, result = cli(capsys, "install", "--target", str(target), "--no-mcp", "--claude-plugin")
    assert (code, result["status"]) == (0, "installed")
    paths = ProjectPaths(target)
    assert mode(paths) == "plugin"
    assert sorted(path.name for path in (target / ".claude").iterdir()) == ["jotta-permissions.json", "settings.json"]
    assert "hooks" not in settings(target)
    assert doctor(paths) == 0
    assert "Claude Code hooks not configured" not in capsys.readouterr().out


def test_the_plugin_is_built_from_the_templates() -> None:
    files = {path.as_posix(): content for path, content in build_plugin.build().items()}
    plugin = "plugins/claude-code"
    manifest = json.loads(files[f"{plugin}/.claude-plugin/plugin.json"])
    assert manifest["name"] == "jotta" and manifest["version"] == build_plugin.plugin_version()
    marketplace = json.loads(files[".claude-plugin/marketplace.json"])
    assert marketplace["plugins"][0]["source"] == f"./{plugin}"

    hooks = json.loads(files[f"{plugin}/hooks/hooks.json"])["hooks"]
    commands = {event: groups[0]["hooks"][0]["command"] for event, groups in hooks.items()}
    assert commands == {
        "PreToolUse": "jotta hook pre-tool-use --plugin",
        "PostToolUse": "jotta hook post-tool-use --plugin",
        "Stop": "jotta hook stop --plugin",
        "SessionStart": "jotta hook session-start --plugin",
    }
    templates = REPO / "src" / "jotta" / "templates" / ".jotta"
    agents = {name.rsplit("/", 1)[1] for name in files if name.startswith(f"{plugin}/agents/")}
    assert agents == {path.name for path in (templates / "agents").glob("*.md")}
    skill = files[f"{plugin}/skills/prd-writer/SKILL.md"]
    assert "Read `.jotta/skills/prd-writer/SKILL.md` in the project" in skill and "/jotta:setup" in skill
    assert "tools: Read, Grep, Glob" in files[f"{plugin}/agents/reviewer.md"]
    assert "jotta install --claude-plugin" in files[f"{plugin}/commands/setup.md"]


@pytest.mark.parametrize(("version", "expected"), [("0.6.0.dev0", "0.6.0-dev.0"), ("1.0.0", "1.0.0")])
def test_the_plugin_version_follows_semver(monkeypatch: pytest.MonkeyPatch, version: str, expected: str) -> None:
    monkeypatch.setattr(build_plugin, "__version__", version)
    assert build_plugin.plugin_version() == expected


def test_the_check_fails_on_a_missing_stale_or_extra_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert build_plugin.main(["--check"], root=tmp_path) == 1
    assert build_plugin.main([], root=tmp_path) == 0
    assert build_plugin.main(["--check"], root=tmp_path) == 0
    plugin = tmp_path / "plugins" / "claude-code"
    (plugin / "commands" / "status.md").write_text("edited\n", encoding="utf-8")
    (plugin / "commands" / "extra.md").write_text("stray\n", encoding="utf-8")
    (plugin / "agents" / "reviewer.md").unlink()
    capsys.readouterr()
    assert build_plugin.main(["--check"], root=tmp_path) == 1
    out = capsys.readouterr().out
    for problem in ("status.md: out of date", "extra.md: not generated", "reviewer.md: missing", "PLUGIN FAILED"):
        assert problem in out
    assert build_plugin.main([], root=tmp_path) == 0
    assert not (plugin / "commands" / "extra.md").exists()
    assert build_plugin.main(["--check"], root=tmp_path) == 0


def test_the_committed_plugin_is_up_to_date() -> None:
    assert build_plugin.problems(REPO, build_plugin.build()) == []
