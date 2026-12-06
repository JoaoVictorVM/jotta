from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from jotta.cli import main as jotta
from jotta.commands import evals as eval_command
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, load_json
from jotta.evals import runner
from jotta.evals.cases import CaseError, load_cases
from jotta.evals.runner import (
    DockerSandbox,
    Execution,
    LocalSandbox,
    agent_command,
    collect_usage,
    envelope,
    image_context,
    prepare_workspace,
    run_case,
)
from jotta.evals.verify import verify_case

REPO = Path(__file__).resolve().parents[1]
EVALS = REPO / "evals"
CASES = load_cases(EVALS / "cases")
BY_ID = {case["id"]: case for case in CASES}

# A scripted agent: it runs the task through Jotta the way the envelope asks, applies the reference solution and
# leaves a Claude Code transcript in its home, so a run goes end to end without a model.
AGENT = """
import json, os, subprocess, sys
from pathlib import Path

task, scope, patch, profile = sys.argv[1:5]
jotta = [sys.executable, "-m", "jotta"]
args = ["--profile", profile, "--interaction", "autonomous", "--destination", "local"]
subprocess.run([*jotta, "session", "start", "--skip-init"], check=True)
subprocess.run([*jotta, "prepare", task, *args, *(["--scope", "change"] if scope == "change" else [])], check=True)
subprocess.run(["git", "apply", "--whitespace=nowarn", patch], check=True)
if scope == "change":
    record = Path(".planning/changes") / task
    record.mkdir(parents=True)
    (record / "brief.md").write_text("Reproduction, expected behavior and regression test.\\n")
    subprocess.run([*jotta, "finish", "--status", "completed-local"], check=True)
else:
    subprocess.run([*jotta, "checkpoint", "--status", "completed", "--evidence", "pytest ok"], check=True)
folder = Path(os.environ["HOME"]) / ".claude" / "projects" / "-work"
folder.mkdir(parents=True)
usage = {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 5000}
entry = {"type": "assistant", "sessionId": "s1", "timestamp": "2026-11-28T10:00:00Z",
         "message": {"id": "m1", "model": "claude-sonnet-5-5", "usage": usage}}
(folder / "s1.jsonl").write_text(json.dumps(entry) + "\\n")
print("done")
"""


def scripted(tmp_path: Path, case: JSONDict, profile: str = "lean") -> Callable[[str, str, str], list[str]]:
    script = tmp_path / "agent.py"
    script.write_text(AGENT, encoding="utf-8")
    patch = str(EVALS / "references" / f"{case['id']}.patch")

    def command(agent: str, model: str, prompt: str) -> list[str]:
        assert "Jotta" in prompt
        return [sys.executable, str(script), case["task"], case["workflow"], patch, profile]

    return command


def git_log(folder: Path) -> list[str]:
    return subprocess.run(
        ["git", "log", "--format=%s"], cwd=folder, capture_output=True, text=True, check=True
    ).stdout.splitlines()


def test_prepare_workspace_solves_the_dependencies_and_installs_jotta(tmp_path: Path) -> None:
    pricing = tmp_path / "pricing.json"
    pricing.write_text(json.dumps({"models": {"claude-*": {"input": 3.0, "output": 15.0}}}), encoding="utf-8")
    workspace = tmp_path / "workspace"
    prepare_workspace(BY_ID["tasks-api-f03-tags"], CASES, EVALS, workspace, "strict", pricing, research="off")
    assert git_log(workspace) == [runner.FIRST_COMMIT]
    paths = ProjectPaths(workspace)
    tasks = {task["id"]: task["status"] for task in load_json(paths.tasks, {})["tasks"]}
    assert tasks["F01"] == "completed"
    assert tasks["F03"] != "completed"
    assert 'query.get("done")' in (workspace / "src" / "tasks_api" / "app.py").read_text(encoding="utf-8")
    config = (paths.harness / "config.yaml").read_text(encoding="utf-8")
    assert "execution_profile: strict" in config
    research = [line for line in config.splitlines() if line.lstrip().startswith("research:")]
    assert research == ["  research: off", "    research: 150000"]
    assert json.loads((paths.policy / "pricing.json").read_text(encoding="utf-8"))["models"]
    assert not (workspace / ".git" / "refs" / "heads" / "references").exists()
    assert subprocess.run(["git", "status", "--porcelain"], cwd=workspace, capture_output=True, text=True).stdout == ""


def test_a_scripted_agent_runs_a_case_end_to_end(tmp_path: Path) -> None:
    case = BY_ID["tasks-api-f01-status-filter"]
    pricing = tmp_path / "pricing.json"
    pricing.write_text(json.dumps({"models": {"claude-sonnet-*": {"input": 3.0, "output": 15.0}}}), encoding="utf-8")
    result = run_case(
        case,
        CASES,
        EVALS,
        tmp_path / "runs",
        LocalSandbox(),
        agent="claude",
        model="claude-sonnet-5-5",
        profile="lean",
        timeout=300,
        pricing=pricing,
        command_for=scripted(tmp_path, case),
        judge=lambda case, workspace, home: {"spec": {"skipped": f"{case['task']} {workspace.name} {home.name}"}},
    )
    assert result["passed"] is True, json.dumps(result["verification"], indent=2)
    assert result["judge"] == {"spec": {"skipped": "F01 workspace home"}}
    assert result["agent_exit_code"] == 0
    assert result["timed_out"] is False
    assert result["checks"]["behavior"] == {"passed": 3, "total": 3}
    assert result["checks"]["process"] == {"passed": 2, "total": 2}
    assert [item["name"] for item in result["verification"]["process"]] == ["check_no_commits", "check_state"]
    assert result["state"]["tasks"]["F01"] == "completed"
    assert result["state"]["effective_profile"] == "lean"
    assert (result["retries"], result["gates"]) == (0, [])
    assert result["state"]["checkpoints"]["F01"] == 1
    assert result["usage"]["totals"]["input_tokens"] == 1000
    assert result["usage"]["totals"]["estimated_cost_usd"] == pytest.approx(0.021)
    # The transcript predates the task periods, so its messages belong to no stage.
    assert (result["research"], list(result["usage"]["by_stage"])) == ("auto", ["unassigned"])
    folder = Path(result["folder"])
    assert json.loads((folder / "result.json").read_text(encoding="utf-8")) == result
    assert "done" in (folder / "agent.log").read_text(encoding="utf-8")
    assert "jotta prepare F01" in (folder / "prompt.txt").read_text(encoding="utf-8")


def test_a_change_run_fails_when_idle_or_committing(tmp_path: Path) -> None:
    case = BY_ID["tasks-api-bug-pagination-offset"]

    def lazy(agent: str, model: str, prompt: str) -> list[str]:
        return [sys.executable, "-c", "print('nothing')"]

    result = run_case(
        case,
        CASES,
        EVALS,
        tmp_path / "runs",
        LocalSandbox(),
        agent="claude",
        model="m",
        profile="lean",
        timeout=60,
        command_for=lazy,
    )
    assert result["passed"] is False
    assert result["checks"]["behavior"]["passed"] < result["checks"]["behavior"]["total"]
    assert result["usage"]["transcripts"] == 0

    result = run_case(
        case,
        CASES,
        EVALS,
        tmp_path / "runs",
        LocalSandbox(),
        agent="claude",
        model="m",
        profile="lean",
        timeout=300,
        command_for=scripted(tmp_path, case),
    )
    assert result["passed"] is True, json.dumps(result["verification"], indent=2)
    workspace = Path(result["folder"]) / "workspace"
    (workspace / "notes.txt").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "notes.txt"], cwd=workspace, check=True)
    subprocess.run(
        ["git", "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-qm", "fix(api): corrige"], cwd=workspace
    )
    verdict = verify_case(case, workspace, EVALS / "verifiers", behavior=False, destination="local")
    assert "a local run must not commit" in verdict["process"][0]["detail"]


def test_a_timeout_stops_the_agent(tmp_path: Path) -> None:
    log = tmp_path / "agent.log"
    execution = runner.execute([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, None, log, 0.5)
    assert execution.timed_out is True
    assert execution.exit_code is None


def test_envelope_and_agent_commands() -> None:
    product = envelope(BY_ID["tasks-api-f04-token-auth"], "strict")
    assert product.startswith("Implement F04 from the PRD")
    assert "`jotta prepare F04`" in product
    assert "--profile strict --interaction autonomous --destination local" in product
    assert "human gate" in product
    change = envelope(BY_ID["tasks-api-bug-pagination-offset"], "lean")
    assert "`jotta prepare fix-pagination-offset --scope change`" in change
    assert agent_command("claude", "m", "p")[:3] == ["claude", "-p", "p"]
    assert "--dangerously-skip-permissions" in agent_command("claude", "m", "p")
    assert agent_command("codex", "m", "p")[:2] == ["codex", "exec"]
    with pytest.raises(CaseError, match="unknown agent"):
        agent_command("other", "m", "p")


def test_docker_command_mounts_only_the_run_and_passes_credentials_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret-value")
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    command = DockerSandbox("jotta-eval:abc").command(
        ["claude", "-p", "x"], tmp_path / "w", tmp_path / "h", runner.AGENT_ENV["claude"], "name"
    )
    assert command[:5] == ["docker", "run", "--rm", "--name", "name"]
    assert f"type=bind,source={(tmp_path / 'w').resolve()},target=/work" in command
    assert f"type=bind,source={(tmp_path / 'h').resolve()},target=/agent-home" in command
    assert command[command.index("ANTHROPIC_API_KEY") - 1] == "--env"
    assert "secret-value" not in " ".join(command)
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in command
    assert command[-4:] == ["jotta-eval:abc", "claude", "-p", "x"]


def test_docker_sandbox_kills_the_container_on_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[list[str], list[str] | None]] = []

    def fake_execute(command: list[str], *args: object, on_timeout: list[str] | None = None) -> Execution:
        calls.append((command, on_timeout))
        return Execution(None, True, 1.0)

    monkeypatch.setattr(runner, "execute", fake_execute)
    result = DockerSandbox("img").run(["x"], tmp_path, tmp_path, (), tmp_path / "log", 1)
    assert result.timed_out is True
    command, kill = calls[0]
    assert kill == ["docker", "kill", command[command.index("--name") + 1]]


def test_the_image_context_holds_only_the_package(tmp_path: Path) -> None:
    first = image_context(REPO, EVALS / "docker" / "Dockerfile", tmp_path / "a")
    files = {path.relative_to(tmp_path / "a").as_posix() for path in (tmp_path / "a").rglob("*") if path.is_file()}
    assert "Dockerfile" in files
    assert "jotta/pyproject.toml" in files
    assert "jotta/src/jotta/cli.py" in files
    top = {"Dockerfile", "jotta/pyproject.toml", "jotta/README.md", "jotta/LICENSE"}
    assert not [name for name in files if name not in top and not name.startswith("jotta/src/jotta/")]
    assert not [name for name in files if name.endswith(".patch") or "__pycache__" in name]
    assert image_context(REPO, EVALS / "docker" / "Dockerfile", tmp_path / "b") == first


def test_build_image_reuses_an_existing_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0 if command[1] == "image" else 1)

    monkeypatch.setattr(subprocess, "run", fake_run)
    tag = runner.build_image(REPO, EVALS)
    assert tag.startswith("jotta-eval:")
    assert [command[1] for command in commands] == ["image"]
    commands.clear()

    def failing_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(subprocess, "run", failing_run)
    with pytest.raises(CaseError, match="docker build"):
        runner.build_image(REPO, EVALS)
    assert [command[1] for command in commands] == ["image", "build"]


def test_collect_usage_reads_both_agents(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    prepare_workspace(BY_ID["tasks-api-f01-status-filter"], CASES, EVALS, workspace, "lean")
    claude = tmp_path / "home" / ".claude" / "projects" / "-work"
    claude.mkdir(parents=True)
    entry = {"type": "assistant", "sessionId": "s", "message": {"id": "a", "model": "m", "usage": {"input_tokens": 7}}}
    (claude / "s.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
    (tmp_path / "home" / ".codex" / "sessions" / "2026").mkdir(parents=True)
    usage = collect_usage(tmp_path / "home", workspace)
    assert usage["transcripts"] == 1
    assert usage["totals"]["input_tokens"] == 7
    assert usage["unpriced_models"] == ["m"]


def namespace(**overrides: object) -> argparse.Namespace:
    defaults = {
        "case": "tasks-api-f01-status-filter",
        "evals": str(EVALS),
        "pricing": None,
        "image": "img",
        "output": None,
        "agent": "claude",
        "model": "m",
        "profile": "lean",
        "timeout": 10.0,
        "judge_model": None,
        "judge_agent": "claude",
    }
    return argparse.Namespace(**{**defaults, **overrides})


def test_eval_command_reports_invalid_runs(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert eval_command.run(namespace()) == 2
    assert "docker is not installed" in capsys.readouterr().out
    monkeypatch.setattr(shutil, "which", lambda name: "docker")
    assert eval_command.run(namespace(case="nope")) == 2
    assert "unknown case nope" in capsys.readouterr().out
    assert eval_command.run(namespace(pricing="missing.json")) == 2
    assert "no pricing file" in capsys.readouterr().out


def test_eval_command_runs_a_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: "docker")
    seen: dict[str, object] = {}

    def fake_run_case(case: JSONDict, *args: object, **kwargs: object) -> JSONDict:
        seen.update(kwargs, sandbox=args[3], output=args[2])
        folder = tmp_path / "run"
        return {
            "run_id": "r",
            "case": case["id"],
            "agent": "claude",
            "model": "m",
            "profile": "lean",
            "passed": False,
            "checks": {},
            "duration_seconds": 1.0,
            "timed_out": False,
            "usage": {"totals": {"estimated_cost_usd": 0.5}},
            "folder": str(folder),
        }

    monkeypatch.setattr(eval_command, "run_case", fake_run_case)
    assert (
        jotta(
            [
                "eval",
                "run",
                "--case",
                "tasks-api-f01-status-filter",
                "--model",
                "m",
                "--image",
                "img",
                "--evals",
                str(EVALS),
                "--output",
                str(tmp_path),
            ]
        )
        == 1
    )
    printed = json.loads(capsys.readouterr().out)
    assert printed["estimated_cost_usd"] == 0.5
    assert printed["result"] == str(tmp_path / "run" / "result.json")
    assert isinstance(seen["sandbox"], DockerSandbox)
    assert seen["output"] == tmp_path.resolve()
    assert eval_command.default_output().parts[-2:] == (".jotta", "eval-runs")
