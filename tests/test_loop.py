from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from jotta.cli import main as jotta
from jotta.commands import loop
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, load_json
from jotta.evals.cases import load_cases
from jotta.evals.runner import Execution

REPO = Path(__file__).resolve().parents[1]
EVALS = REPO / "evals"
CASES = {case["task"]: case for case in load_cases(EVALS / "cases") if case["fixture"] == "tasks-api"}
PYTHON = f'"{sys.executable}"'
# The gate fails while a file named `broken` exists, so a scripted agent can fail it and fix it.
NOT_BROKEN = f"{PYTHON} -c \"import pathlib, sys; sys.exit(pathlib.Path('broken').exists())\""
FAILING = f'{PYTHON} -c "import sys; sys.exit(1)"'

# A scripted agent. Each call takes the next action of its plan, records the prompt it received and, unless told
# otherwise, writes a file for its task and records the task as completed, as the loop's prompt asks.
AGENT = """
import json, re, subprocess, sys
from pathlib import Path

prompt, plan, calls = sys.stdin.read(), json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2])
task = re.search(r"Task: (\\S+)", prompt).group(1)
done = calls.read_text().splitlines() if calls.exists() else []
with calls.open("a") as log:
    log.write(json.dumps({"task": task, "prompt": prompt}) + "\\n")
action = plan[len(done)] if len(done) < len(plan) else "complete"
jotta = [sys.executable, "-m", "jotta"]
if action == "crash":
    sys.exit(3)
if action == "silent":
    sys.exit(0)
if action == "block":
    blocker = "authentication-model-change: a person must approve the token model"
    subprocess.run([*jotta, "checkpoint", "--status", "blocked", "--blocker", blocker], check=True)
    sys.exit(0)
if action == "patch":
    subprocess.run(["git", "apply", "--whitespace=nowarn", sys.argv[3 + ["F01", "F02"].index(task)]], check=True)
broken = Path("broken")
if action == "break":
    broken.write_text("x")
elif broken.exists():
    broken.unlink()
Path(task + ".txt").write_text("done")
subprocess.run([*jotta, "checkpoint", "--status", "completed", "--evidence", "scripted agent"], check=True)
"""


def scripted(folder: Path, plan: list[str], *patches: Path) -> loop.CommandFor:
    script = folder / "agent.py"
    script.write_text(AGENT, encoding="utf-8")
    (folder / "plan.json").write_text(json.dumps(plan), encoding="utf-8")

    def command(agent: str, model: str | None, extra: list[str]) -> list[str]:
        files = [str(folder / "plan.json"), str(folder / "calls.jsonl")]
        return [sys.executable, str(script), *files, *(str(patch) for patch in patches)]

    return command


def calls(folder: Path) -> list[JSONDict]:
    path = folder / "calls.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def set_smoke(project: Path, *commands: str) -> None:
    path = project / ".jotta" / "sensors" / "computational" / "gates.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["profiles"]["smoke"] = list(commands)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def synced(project: Path) -> Path:
    """The template project with its tasks synchronized and a gate a scripted agent can fail."""
    assert jotta(["--root", str(project), "sync-tasks"]) == 0
    set_smoke(project, NOT_BROKEN)
    return project


def new_loop(project: Path, command_for: loop.CommandFor, **options: object) -> loop.Loop:
    settings: dict[str, object] = {
        "agent": "claude",
        "model": None,
        "profile": "lean",
        "retries": 3,
        "gate": None,
        "timeout": 120.0,
        "max_tasks": None,
        "agent_args": [],
        **options,
    }
    return loop.Loop(ProjectPaths(project), command_for=command_for, **settings)  # type: ignore[arg-type]


def statuses(project: Path) -> dict[str, str]:
    return {task["id"]: task["status"] for task in load_json(ProjectPaths(project).tasks, {})["tasks"]}


def test_the_loop_works_through_the_ready_tasks_in_dependency_order(synced: Path, tmp_path: Path) -> None:
    state, code = new_loop(synced, scripted(tmp_path, [])).run(skip_init=True)
    assert (code, state["status"], state["stop_reason"]) == (0, "completed", "no task is ready")
    assert state["completed"] == ["F01", "F02", "F03"]
    assert [call["task"] for call in calls(tmp_path)] == ["F01", "F02", "F03"]
    assert set(statuses(synced).values()) == {"completed"}
    assert all((synced / f"{task}.txt").exists() for task in ("F01", "F02", "F03"))
    attempt = state["attempts"][0]
    assert (attempt["outcome"], attempt["gate"]["profile"], attempt["gate"]["status"]) == (
        "completed",
        "smoke",
        "passed",
    )
    assert (synced / attempt["log"]).is_file()
    saved = load_json(ProjectPaths(synced).state / "loop.json", {})
    assert saved["status"] == "completed"
    prompt = calls(tmp_path)[0]["prompt"]
    assert "Task: F01" in prompt and ".jotta/runtime/context/f01-implementer.json" in prompt
    assert "attempt" not in prompt


def test_a_failed_attempt_is_recorded_and_retried_with_its_reason(synced: Path, tmp_path: Path) -> None:
    state, code = new_loop(synced, scripted(tmp_path, ["crash", "break", "complete"]), max_tasks=1).run(skip_init=True)
    assert (code, state["completed"], state["stop_reason"]) == (0, ["F01"], "reached --max-tasks 1")
    assert [item["outcome"] for item in state["attempts"]] == ["failed", "failed", "completed"]
    assert "exited with code 3" in state["attempts"][0]["reason"]
    assert state["attempts"][1]["reason"] == "the `smoke` gate failed"
    prompts = [call["prompt"] for call in calls(tmp_path)]
    assert "attempt 2 of 4. The previous attempt failed: the agent exited with code 3" in prompts[1]
    assert "attempt 3 of 4. The previous attempt failed: the `smoke` gate failed" in prompts[2]
    assert "$ " in prompts[2]
    task = next(item for item in load_json(ProjectPaths(synced).tasks, {})["tasks"] if item["id"] == "F01")
    receipts = [item["receipt"] for item in task["evidence"]]
    assert any("attempt 1 of 4 failed" in receipt for receipt in receipts)
    assert receipts[-1].startswith("jotta loop: the `smoke` gate passed (.jotta/runtime/receipts/")
    assert statuses(synced)["F02"] == "pending"


def test_a_task_that_keeps_failing_stops_the_loop(synced: Path, tmp_path: Path) -> None:
    state, code = new_loop(synced, scripted(tmp_path, ["silent", "silent"]), retries=1).run(skip_init=True)
    assert (code, state["status"]) == (1, "failed")
    assert state["stop_reason"].startswith("F01 failed 2 attempts; the last one: the agent stopped without recording")
    assert statuses(synced)["F01"] == "failed"
    run = load_json(ProjectPaths(synced).run, {})
    assert (run["status"], run["blocker"].startswith("jotta loop attempt 2 of 2 failed")) == ("failed", True)


def test_a_human_gate_stops_the_loop(synced: Path, tmp_path: Path) -> None:
    state, code = new_loop(synced, scripted(tmp_path, ["block"])).run(skip_init=True)
    assert (code, state["status"]) == (1, "blocked")
    assert "authentication-model-change" in state["stop_reason"]
    assert statuses(synced)["F01"] == "blocked"
    assert len(calls(tmp_path)) == 1


def test_a_red_project_is_never_handed_to_the_agent(synced: Path, tmp_path: Path) -> None:
    set_smoke(synced, FAILING)
    state, code = new_loop(synced, scripted(tmp_path, [])).run(skip_init=True)
    assert (code, state["status"], state["session"]["status"]) == (1, "red", "red")
    assert "Before any new task, fix it" in state["stop_reason"]
    assert calls(tmp_path) == []


def test_a_refused_prepare_stops_the_loop(synced: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loop, "call", lambda paths, *args: (1, {"status": "blocked", "budget": {"status": "over"}}))
    state, code = new_loop(synced, scripted(tmp_path, [])).run(skip_init=True)
    assert (code, state["status"]) == (1, "blocked")
    assert state["stop_reason"].startswith("jotta prepare F01 stopped:")
    assert calls(tmp_path) == []


def test_an_agent_that_cannot_start_or_runs_out_of_time_fails_the_attempt(synced: Path, tmp_path: Path) -> None:
    log = tmp_path / "logs" / "missing.log"
    execution = loop.launch(["jotta-no-such-agent"], "prompt", synced, log, 5)
    assert (execution.exit_code, execution.timed_out) == (None, False)
    assert "could not start jotta-no-such-agent" in log.read_text(encoding="utf-8")

    def slow(argv: list[str], prompt: str, root: Path, log: Path, timeout: float) -> Execution:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("", encoding="utf-8")
        return Execution(None, True, timeout)

    attempt = new_loop(synced, scripted(tmp_path, []), retries=0, timeout=7.0)
    attempt.launcher = slow
    state, code = attempt.run(skip_init=True)
    assert (code, state["status"]) == (1, "failed")
    assert state["attempts"][0]["reason"] == "the agent ran out of time after 7 seconds"


def test_the_loop_completes_two_fixture_tasks_in_sequence(tmp_path: Path) -> None:
    project = tmp_path / "tasks-api"
    shutil.copytree(EVALS / "fixtures" / "tasks-api", project, ignore=shutil.ignore_patterns("__pycache__"))
    identity = ["-c", "user.name=Eval", "-c", "user.email=eval@example.com", "-c", "core.autocrlf=false"]
    for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "chore: fixture inicial"]):
        subprocess.run(["git", *identity, *args], cwd=project, check=True, capture_output=True)
    assert jotta(["install", "--target", str(project)]) == 0
    shutil.copyfile(project / "PRD.md", project / ".planning" / "PRD.md")
    assert jotta(["--root", str(project), "sync-tasks"]) == 0
    patches = [EVALS / "references" / f"{CASES[task]['id']}.patch" for task in ("F01", "F02")]
    agent = scripted(tmp_path, ["patch", "patch"], *patches)

    state, code = new_loop(project, agent, max_tasks=2).run(skip_init=True)
    assert (code, state["status"], state["completed"]) == (0, "completed", ["F01", "F02"]), state
    assert [item["outcome"] for item in state["attempts"]] == ["completed", "completed"]
    # Each task passed the fixture's own tests as the loop's gate, and both reference solutions are in the files.
    gates = [item["gate"] for item in state["attempts"]]
    assert [(gate["profile"], gate["status"]) for gate in gates] == [("smoke", "passed"), ("smoke", "passed")]
    for patch in patches:
        reverse = ["git", "apply", "-R", "--check", "--whitespace=nowarn", str(patch)]
        assert subprocess.run(reverse, cwd=project, capture_output=True).returncode == 0, patch
    assert statuses(project)["F01"] == statuses(project)["F02"] == "completed"


def test_agent_commands_and_settings(project: Path) -> None:
    assert loop.agent_command("claude", "sonnet", ["--permission-mode", "acceptEdits"]) == [
        "claude",
        "-p",
        "--model",
        "sonnet",
        "--output-format",
        "json",
        "--permission-mode",
        "acceptEdits",
    ]
    assert loop.agent_command("codex", None, []) == ["codex", "exec", "--full-auto", "-"]
    with pytest.raises(ValueError, match="unknown agent"):
        loop.agent_command("other", None, [])
    assert loop.call(ProjectPaths(project), "checkpoint", "--status", "nope") == (2, {})
    paths = ProjectPaths(project)
    assert loop.config_retries(paths) == 3
    config = paths.harness / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("retries: 3", "retries: many"), encoding="utf-8")
    assert loop.config_retries(paths) == loop.DEFAULT_RETRIES
    gates: JSONDict = {
        "profiles": {"smoke": ["a"], "feature": ["b"], "full": []},
        "completion": {"profiles": {"lean": "full", "strict": "feature", "manual-classic": None}},
    }
    assert [loop.gate_for(gates, name) for name in ("strict", "manual-classic", "lean")] == [
        "feature",
        "smoke",
        "smoke",
    ]


def test_the_command_validates_and_prints_the_state(
    synced: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = ["--root", str(synced), "loop"]
    assert jotta([*root, "--profile", "quick"]) == 2
    assert "unknown profile quick" in capsys.readouterr().out
    assert jotta([*root, "--gate", "nightly"]) == 2
    assert "unknown quality profile nightly" in capsys.readouterr().out

    seen: list[argparse.Namespace] = []

    def fake_run(self: loop.Loop, *, skip_init: bool = False) -> tuple[JSONDict, int]:
        seen.append(argparse.Namespace(skip_init=skip_init, retries=self.retries, profile=self.profile))
        return {"status": "completed"}, 0

    monkeypatch.setattr(loop.Loop, "run", fake_run)
    assert jotta([*root, "--skip-init", "--retries", "1", "--agent-arg=--verbose"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "completed"}
    assert vars(seen[0]) == {"skip_init": True, "retries": 1, "profile": "lean"}
