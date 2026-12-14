from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from jotta.adapters.codex import missing_hooks, mode
from jotta.adapters.common import set_adapter_mode
from jotta.cli import main
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict

REPO = Path(__file__).resolve().parents[1]
FORCE_PUSH = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git push --force"}}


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


def jotta_hooks(project: Path) -> list[str]:
    data = json.loads((project / ".codex" / "hooks.json").read_text(encoding="utf-8"))
    return [
        hook["command"]
        for groups in (data.get("hooks") or {}).values()
        for group in groups
        for hook in group["hooks"]
        if hook["command"].startswith("jotta hook")
    ]


def hook(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], cwd: Path, *flags: str
) -> tuple[int, str]:
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({**FORCE_PUSH, "cwd": str(cwd)})))
    code = main(["hook", "pre-tool-use", "--agent", "codex", *flags])
    return code, capsys.readouterr().out


def test_codex_plugin_mode_keeps_what_a_plugin_cannot_carry(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = str(project)
    cli(capsys, "--root", root, "adapter", "codex")
    assert len(jotta_hooks(project)) == 4
    code, result = cli(capsys, "--root", root, "adapter", "codex", "--mode", "plugin")
    assert (code, result["status"], result["mode"]) == (0, "configured", "plugin")
    assert ".agents/skills/prd-writer/SKILL.md" in result["removed"]
    assert jotta_hooks(project) == []
    assert not (project / ".agents" / "skills").exists()
    for kept in ("config.toml", "rules/jotta.rules", "agents/reviewer.toml"):
        assert (project / ".codex" / kept).is_file(), kept
    paths = ProjectPaths(project)
    assert mode(paths) == "plugin" and missing_hooks(paths) == []
    assert cli(capsys, "--root", root, "adapter", "codex")[1]["written"] == []

    cli(capsys, "--root", root, "adapter", "codex", "--mode", "project")
    assert len(jotta_hooks(project)) == 4 and mode(paths) == "project"


def test_plugin_mode_without_codex_hooks_writes_no_hook_file(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    set_adapter_mode(ProjectPaths(project), "codex", "plugin")
    code, result = cli(capsys, "--root", str(project), "adapter", "codex")
    assert code == 0 and ".codex/hooks.json" not in result["written"]
    assert not (project / ".codex" / "hooks.json").exists()


def test_each_agent_has_its_own_mode(project: Path) -> None:
    paths = ProjectPaths(project)
    set_adapter_mode(paths, "codex", "plugin")
    config = (paths.harness / "config.yaml").read_text(encoding="utf-8")
    assert "  claude: project\n  codex: plugin\n" in config
    assert mode(paths) == "plugin"


def test_codex_plugin_hooks_answer_only_in_codex_plugin_mode(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert hook(monkeypatch, capsys, project, "--plugin") == (0, "")
    set_adapter_mode(ProjectPaths(project), "claude", "plugin")
    assert hook(monkeypatch, capsys, project, "--plugin") == (0, ""), "the Claude Code mode does not count"
    set_adapter_mode(ProjectPaths(project), "codex", "plugin")
    code, out = hook(monkeypatch, capsys, project, "--plugin")
    assert code == 0 and json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_install_can_hand_codex_to_the_plugin(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = tmp_path / "app"
    target.mkdir()
    code, result = cli(capsys, "install", "--target", str(target), "--no-mcp", "--codex-plugin")
    assert (code, result["status"]) == (0, "installed")
    paths = ProjectPaths(target)
    assert mode(paths) == "plugin"
    assert not (target / ".codex" / "hooks.json").exists()
    assert not (target / ".agents" / "skills").exists()
    assert (target / ".codex" / "rules" / "jotta.rules").is_file()
    assert (target / ".claude" / "skills").is_dir(), "Claude Code keeps its own mode"


def test_the_codex_plugin_is_built_from_the_templates() -> None:
    files = {path.as_posix(): content for path, content in build_plugin.build().items()}
    plugin = "plugins/codex"
    manifest = json.loads(files[f"{plugin}/.codex-plugin/plugin.json"])
    assert (manifest["name"], manifest["skills"], manifest["hooks"]) == ("jotta", "./skills/", "./hooks/hooks.json")
    assert manifest["version"] == build_plugin.plugin_version() and manifest["author"]["name"]
    assert manifest["interface"]["displayName"] == "Jotta"
    marketplace = json.loads(files[".agents/plugins/marketplace.json"])
    entry = marketplace["plugins"][0]
    assert entry["source"] == {"source": "local", "path": f"./{plugin}"}
    assert entry["policy"]["installation"] == "AVAILABLE"

    hooks = json.loads(files[f"{plugin}/hooks/hooks.json"])["hooks"]
    assert {event: groups[0]["hooks"][0]["command"] for event, groups in hooks.items()} == {
        "PreToolUse": "jotta hook pre-tool-use --agent codex --plugin",
        "PostToolUse": "jotta hook post-tool-use --agent codex --plugin",
        "Stop": "jotta hook stop --agent codex --plugin",
        "SessionStart": "jotta hook session-start --agent codex --plugin",
    }
    assert hooks["PreToolUse"][0]["matcher"] == "Bash|apply_patch"
    assert "jotta install --codex-plugin" in files[f"{plugin}/skills/setup/SKILL.md"]
    assert "`jotta:setup` skill" in files[f"{plugin}/skills/prd-writer/SKILL.md"]
    assert not any(name.startswith(f"{plugin}/agents/") for name in files), "Codex plugins carry no agents"


def test_the_check_covers_the_codex_plugin(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert build_plugin.main([], root=tmp_path) == 0
    (tmp_path / "plugins" / "codex" / "skills" / "stray").mkdir()
    (tmp_path / "plugins" / "codex" / "skills" / "stray" / "SKILL.md").write_text("x\n", encoding="utf-8")
    (tmp_path / ".agents" / "plugins" / "marketplace.json").unlink()
    capsys.readouterr()
    assert build_plugin.main(["--check"], root=tmp_path) == 1
    out = capsys.readouterr().out
    assert "plugins/codex/skills/stray/SKILL.md: not generated" in out
    assert ".agents/plugins/marketplace.json: missing" in out
