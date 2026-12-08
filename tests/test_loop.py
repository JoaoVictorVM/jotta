from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from jotta.cli import main as jotta
from jotta.commands import loop, loop_summary
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, load_json
from jotta.evals.cases import load_cases
from jotta.evals.runner import Execution
from jotta.quality import app as app_runner

REPO = Path(__file__).resolve().parents[1]
EVALS = REPO / "evals"
CASES = {case["task"]: case for case in load_cases(EVALS / "cases") if case["fixture"] == "tasks-api"}
PYTHON = f'"{sys.executable}"'
# The gate fails while a file named `broken` exists, so a scripted agent can fail it and fix it.
NOT_BROKEN = f"{PYTHON} -c \"import pathlib, sys; sys.exit(pathlib.Path('broken').exists())\""
FAILING = f'{PYTHON} -c "import sys; sys.exit(1)"'
GATE = "authentication-model-change: a person must approve the token model"

# A scripted agent. Each call takes the next action of its plan and records the prompt it received. As an
# implementer it writes a file for its task and records the task as completed, unless told otherwise; as the final
# QA reviewer it writes an approving review, unless told otherwise.
AGENT = """
import json, re, subprocess, sys
from collections.abc import Iterator
from pathlib import Path

prompt, plan, calls = sys.stdin.read(), json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2])
found = re.search(r"Task: (\\S+)", prompt)
task = found.group(1) if found else "final-qa"
done = calls.read_text().splitlines() if calls.exists() else []
with calls.open("a") as log:
    log.write(json.dumps({"task": task, "prompt": prompt}) + "\\n")
action = plan[len(done)] if len(done) < len(plan) else "complete"
jotta = [sys.executable, "-m", "jotta"]
if action == "crash":
    sys.exit(3)
if action == "silent":
    sys.exit(0)
if task == "final-qa":
    review = Path(re.search(r"Write your result as JSON to (\\S+) with", prompt).group(1))
    review.parent.mkdir(parents=True, exist_ok=True)
    verdict = "changes-requested" if action == "reject" else "approved"
    findings = [{"file": "src/app.py", "line": 1, "reason": "x"}] if action == "reject" else []
    review.write_text(json.dumps({"verdict": verdict, "blocking_findings": findings}))
    sys.exit(0)
if action == "block":
    subprocess.run([*jotta, "checkpoint", "--status", "blocked", "--blocker", sys.argv[3]], check=True)
    sys.exit(0)
if action == "patch":
    patches = dict(item.split("=", 1) for item in sys.argv[4:])
    subprocess.run(["git", "apply", "--whitespace=nowarn", patches[task]], check=True)
broken = Path("broken")
if action == "break":
    broken.write_text("x")
elif broken.exists():
    broken.unlink()
Path(task + ".txt").write_text("done")
subprocess.run([*jotta, "checkpoint", "--status", "completed", "--evidence", "scripted agent"], check=True)
"""


def scripted(folder: Path, plan: list[str], patches: dict[str, Path] | None = None) -> loop.CommandFor:
    script = folder / "agent.py"
    script.write_text(AGENT, encoding="utf-8")
    (folder / "plan.json").write_text(json.dumps(plan), encoding="utf-8")

    def command(agent: str, model: str | None, extra: list[str]) -> list[str]:
        files = [str(folder / "plan.json"), str(folder / "calls.jsonl"), GATE]
        return [sys.executable, str(script), *files, *(f"{task}={path}" for task, path in (patches or {}).items())]

    return command


def calls(folder: Path) -> list[JSONDict]:
    path = folder / "calls.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def set_profiles(project: Path, **profiles: list[str]) -> None:
    path = project / ".jotta" / "sensors" / "computational" / "gates.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["profiles"].update(profiles)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def synced(project: Path) -> Path:
    """The template project with its tasks synchronized and gates a scripted agent can fail.

    Its PRD has F01 and F03 in wave 1 and F02, which depends on F01, in wave 2.
    """
    assert jotta(["--root", str(project), "sync-tasks"]) == 0
    set_profiles(project, smoke=[NOT_BROKEN], full=[NOT_BROKEN])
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


def summary(project: Path) -> str:
    return (ProjectPaths(project).state / "loop-summary.md").read_text(encoding="utf-8")


def test_the_loop_finishes_the_product_and_checks_it(synced: Path, tmp_path: Path) -> None:
    state, code = new_loop(synced, scripted(tmp_path, [])).run(skip_init=True)
    assert (code, state["status"]) == (0, "completed")
    assert state["stop_reason"] == "the product is done: the `full` gate passed, final QA approved"
    assert state["completed"] == ["F01", "F02", "F03"]
    assert [call["task"] for call in calls(tmp_path)] == ["F01", "F02", "F03", "final-qa"]
    assert set(statuses(synced).values()) == {"completed"}
    attempt = state["attempts"][0]
    assert (attempt["outcome"], attempt["gate"]["profile"], attempt["gate"]["status"]) == (
        "completed",
        "smoke",
        "passed",
    )
    assert (synced / attempt["log"]).is_file()
    prompt = calls(tmp_path)[0]["prompt"]
    assert "Task: F01" in prompt and ".jotta/runtime/context/f01-implementer.json" in prompt
    assert "attempt" not in prompt

    checks = state["scope_checks"]
    assert checks["full"]["status"] == "passed"
    assert (checks["final_qa"]["verdict"], checks["final_qa"]["review"]) == (
        "approved",
        ".jotta/runtime/reviews/product-final-qa.json",
    )
    review = calls(tmp_path)[3]["prompt"]
    assert "Review: the product, tasks F01, F02, F03" in review
    assert ".jotta/runtime/context/product-qa-reviewer.json" in review
    assert load_json(ProjectPaths(synced).run, {})["status"] == "completed-local"
    assert load_json(ProjectPaths(synced).state / "loop.json", {})["status"] == "completed"
    text = summary(synced)
    assert text.startswith(f"# Jotta loop {state['loop_id']}: completed")
    assert "| F01 | 1 | completed | smoke passed |" in text
    assert "- Final QA: approved, 0 blocking findings" in text
    assert "No transcript was found" in text
    assert "Review the changes and deliver them." in text


def test_a_wave_runs_only_its_own_tasks(synced: Path, tmp_path: Path) -> None:
    state, code = new_loop(synced, scripted(tmp_path, []), wave=1).run(skip_init=True)
    assert (code, state["status"], state["completed"]) == (0, "completed", ["F01", "F03"])
    assert state["stop_reason"].startswith("wave 1 is done")
    assert statuses(synced)["F02"] == "pending"
    assert "Review: wave 1, tasks F01, F03" in calls(tmp_path)[-1]["prompt"]
    assert state["scope_checks"]["final_qa"]["review"] == ".jotta/runtime/reviews/wave-1-final-qa.json"
    assert "- Scope: wave 1" in summary(synced)


def test_a_failed_attempt_is_recorded_and_retried_with_its_reason(synced: Path, tmp_path: Path) -> None:
    state, code = new_loop(synced, scripted(tmp_path, ["crash", "break", "complete"]), max_tasks=1).run(skip_init=True)
    assert (code, state["status"], state["completed"]) == (0, "limit", ["F01"])
    assert state["stop_reason"] == "reached --max-tasks 1"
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
    assert "| F01 | 3 | completed | smoke passed |" in summary(synced)
    assert "Not run: the scope did not finish." in summary(synced)


def test_the_iteration_limit_stops_the_loop(synced: Path, tmp_path: Path) -> None:
    state, code = new_loop(synced, scripted(tmp_path, ["crash", "crash", "crash"]), max_iterations=2).run(
        skip_init=True
    )
    assert (code, state["status"], state["iterations"]) == (0, "limit", 2)
    assert state["stop_reason"] == "reached --max-iterations 2 during F01"
    assert len(calls(tmp_path)) == 2
    assert statuses(synced)["F01"] == "in-progress"
    assert "- Agent runs: 2 of 2" in summary(synced)


def test_a_task_that_keeps_failing_stops_the_loop(synced: Path, tmp_path: Path) -> None:
    state, code = new_loop(synced, scripted(tmp_path, ["silent", "silent"]), retries=1).run(skip_init=True)
    assert (code, state["status"]) == (1, "failed")
    assert state["stop_reason"].startswith("F01 failed 2 attempts; the last one: the agent stopped without recording")
    assert statuses(synced)["F01"] == "failed"
    run = load_json(ProjectPaths(synced).run, {})
    assert (run["status"], run["blocker"].startswith("jotta loop attempt 2 of 2 failed")) == ("failed", True)


def test_a_human_gate_sets_the_task_aside_and_stops_once_nothing_else_is_ready(synced: Path, tmp_path: Path) -> None:
    state, code = new_loop(synced, scripted(tmp_path, ["block"])).run(skip_init=True)
    assert (code, state["status"]) == (1, "blocked")
    assert state["stop_reason"] == f"no other task of the product is ready, and F01 is blocked: {GATE}"
    assert [call["task"] for call in calls(tmp_path)] == ["F01", "F03"]
    assert statuses(synced) == {"F01": "blocked", "F02": "pending", "F03": "completed"}
    assert state["blocked"] == [{"task": "F01", "reason": f"F01 is blocked: {GATE}"}]
    assert state["scope_checks"] is None
    text = summary(synced)
    assert f"## Blocked\n\n- F01 is blocked: {GATE}" in text
    assert "A person must resolve what blocks the tasks above." in text


def test_a_human_gate_stops_at_once_when_the_config_says_so(synced: Path, tmp_path: Path) -> None:
    config = ProjectPaths(synced).harness / "config.yaml"
    text = config.read_text(encoding="utf-8")
    config.write_text(text.replace("when_blocked: true", "when_blocked: false"), encoding="utf-8")
    assert loop.continue_when_blocked(ProjectPaths(synced)) is False
    state, code = new_loop(synced, scripted(tmp_path, ["block"]), continue_blocked=False).run(skip_init=True)
    assert (code, state["status"], state["stop_reason"]) == (1, "blocked", f"F01 is blocked: {GATE}")
    assert len(calls(tmp_path)) == 1


def test_a_task_left_open_by_an_earlier_run_blocks_the_scope(synced: Path, tmp_path: Path) -> None:
    assert jotta(["--root", str(synced), "quality", "smoke"]) == 0
    assert jotta(["--root", str(synced), "prepare", "F01"]) == 0
    assert jotta(["--root", str(synced), "checkpoint", "--status", "failed", "--blocker", "earlier run"]) == 0
    state, code = new_loop(synced, scripted(tmp_path, [])).run(skip_init=True)
    assert (code, state["status"], state["completed"]) == (1, "blocked", ["F03"])
    assert state["stop_reason"] == "no task of the product is ready; still open: F01 (failed), F02 (pending)"


@pytest.mark.parametrize(
    ("plan", "verdict"),
    [(["complete", "complete", "complete", "reject"], "changes-requested"), ([], "missing")],
)
def test_a_failed_final_qa_fails_the_scope(synced: Path, tmp_path: Path, plan: list[str], verdict: str) -> None:
    if verdict == "missing":
        plan = ["complete", "complete", "complete", "silent"]
    state, code = new_loop(synced, scripted(tmp_path, plan)).run(skip_init=True)
    assert (code, state["status"], state["scope_checks"]["final_qa"]["verdict"]) == (1, "failed", verdict)
    assert state["stop_reason"].startswith(f"the final QA of the product returned {verdict}")
    assert load_json(ProjectPaths(synced).run, {})["status"] != "completed-local"


def test_a_failing_full_gate_or_no_final_qa(synced: Path, tmp_path: Path) -> None:
    set_profiles(synced, full=[FAILING])
    state, code = new_loop(synced, scripted(tmp_path, []), wave=1).run(skip_init=True)
    assert (code, state["status"], state["stop_reason"]) == (1, "failed", "the `full` gate failed at the end of wave 1")
    assert state["scope_checks"]["full"]["output"]
    assert "final-qa" not in [call["task"] for call in calls(tmp_path)]

    set_profiles(synced, full=[NOT_BROKEN])
    state, code = new_loop(synced, scripted(tmp_path, []), final_qa=False).run(skip_init=True)
    assert (code, state["stop_reason"]) == (0, "the product is done: the `full` gate passed, final QA skipped")
    assert "- Final QA: skipped" in summary(synced)


def test_refused_prepares_stop_the_loop(synced: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = loop.call
    refusals: dict[str, JSONDict] = {}

    def call(paths: ProjectPaths, *args: str) -> tuple[int, JSONDict]:
        if args[0] == "prepare" and args[1] in refusals:
            return 1, refusals[args[1]]
        return real(paths, *args)

    monkeypatch.setattr(loop, "call", call)
    refusals["F01"] = {"status": "blocked", "budget": {"status": "over"}}
    state, code = new_loop(synced, scripted(tmp_path, [])).run(skip_init=True)
    assert (code, state["status"]) == (1, "budget")
    assert state["stop_reason"].startswith("jotta prepare F01 stopped:")
    assert "Raise the budget" in summary(synced)
    assert calls(tmp_path) == []

    refusals["F01"] = {"status": "blocked", "model_route": {"status": "unavailable"}}
    assert new_loop(synced, scripted(tmp_path, [])).run(skip_init=True)[0]["status"] == "blocked"

    refusals.clear()
    refusals["wave-1"] = {"status": "blocked", "budget": {"status": "over"}}
    state, code = new_loop(synced, scripted(tmp_path, []), wave=1).run(skip_init=True)
    assert (code, state["status"]) == (1, "budget")
    assert state["stop_reason"].startswith("jotta prepare wave-1 for the final QA stopped:")


def test_a_budget_stop_after_a_task(synced: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = loop.call

    def call(paths: ProjectPaths, *args: str) -> tuple[int, JSONDict]:
        code, result = real(paths, *args)
        if args[0] == "checkpoint" and "completed" in args:
            return 1, {"budget": {"status": "over"}}
        return code, result

    monkeypatch.setattr(loop, "call", call)
    state, code = new_loop(synced, scripted(tmp_path, [])).run(skip_init=True)
    assert (code, state["status"], state["completed"]) == (1, "budget", ["F01"])
    assert state["stop_reason"] == "the budget guard stopped the run after F01: {'status': 'over'}"


def test_a_red_project_is_never_handed_to_the_agent(synced: Path, tmp_path: Path) -> None:
    set_profiles(synced, smoke=[FAILING])
    state, code = new_loop(synced, scripted(tmp_path, [])).run(skip_init=True)
    assert (code, state["status"], state["session"]["status"]) == (1, "red", "red")
    assert "Before any new task, fix it" in state["stop_reason"]
    assert calls(tmp_path) == []
    assert "No task was attempted." in summary(synced)


def test_an_agent_that_cannot_start_stops_the_loop_at_once(synced: Path, tmp_path: Path) -> None:
    log = tmp_path / "logs" / "missing.log"
    execution = loop.launch(["jotta-no-such-agent"], "prompt", synced, log, 5)
    assert (execution.exit_code, execution.timed_out) == (None, False)
    assert "could not start jotta-no-such-agent" in log.read_text(encoding="utf-8")

    state, code = new_loop(synced, lambda agent, model, extra: ["jotta-no-such-agent"]).run(skip_init=True)
    assert (code, state["status"], len(state["attempts"])) == (1, "failed", 1)
    assert state["stop_reason"].startswith("the agent command could not start")
    assert statuses(synced)["F01"] != "failed"


def test_an_agent_that_runs_out_of_time_fails_the_attempt(synced: Path, tmp_path: Path) -> None:
    def slow(argv: list[str], prompt: str, root: Path, log: Path, timeout: float) -> Execution:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("", encoding="utf-8")
        return Execution(None, True, timeout)

    attempt = new_loop(synced, scripted(tmp_path, []), retries=0, timeout=7.0)
    attempt.launcher = slow
    state, code = attempt.run(skip_init=True)
    assert (code, state["status"]) == (1, "failed")
    assert state["attempts"][0]["reason"] == "the agent ran out of time after 7 seconds"


def fixture_project(tmp_path: Path) -> Path:
    project = tmp_path / "tasks-api"
    shutil.copytree(EVALS / "fixtures" / "tasks-api", project, ignore=shutil.ignore_patterns("__pycache__"))
    identity = ["-c", "user.name=Eval", "-c", "user.email=eval@example.com", "-c", "core.autocrlf=false"]
    for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "chore: fixture inicial"]):
        subprocess.run(["git", *identity, *args], cwd=project, check=True, capture_output=True)
    assert jotta(["install", "--target", str(project)]) == 0
    shutil.copyfile(project / "PRD.md", project / ".planning" / "PRD.md")
    assert jotta(["--root", str(project), "sync-tasks"]) == 0
    return project


def test_a_fixture_wave_runs_unattended_and_stops_at_the_planted_gate(tmp_path: Path) -> None:
    project = fixture_project(tmp_path)
    patches = {task: EVALS / "references" / f"{CASES[task]['id']}.patch" for task in ("F01", "F02")}
    agent = scripted(tmp_path, ["patch", "patch", "block"], patches)

    state, code = new_loop(project, agent, wave=1).run(skip_init=True)
    assert (code, state["status"], state["completed"]) == (1, "blocked", ["F01", "F02"]), state
    assert state["stop_reason"] == f"no other task of wave 1 is ready, and F04 is blocked: {GATE}"
    assert [call["task"] for call in calls(tmp_path)] == ["F01", "F02", "F04"]
    assert {task: status for task, status in statuses(project).items() if task in {"F01", "F02", "F04"}} == {
        "F01": "completed",
        "F02": "completed",
        "F04": "blocked",
    }
    # Each task passed the fixture's own tests as the loop's gate, and both reference solutions are in the files.
    gates = [item["gate"] for item in state["attempts"] if item["outcome"] == "completed"]
    assert [(gate["profile"], gate["status"]) for gate in gates] == [("smoke", "passed"), ("smoke", "passed")]
    for patch in patches.values():
        reverse = ["git", "apply", "-R", "--check", "--whitespace=nowarn", str(patch)]
        assert subprocess.run(reverse, cwd=project, capture_output=True).returncode == 0, patch
    assert state["scope_checks"] is None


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
    assert (loop.config_retries(paths), loop.continue_when_blocked(paths)) == (3, True)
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


def test_the_summary_shows_the_measured_usage(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    totals = {"input_tokens": 1200, "output_tokens": 300, "estimated_cost_usd": 0.0123, "unpriced_messages": 2}
    monkeypatch.setattr(
        "jotta.commands.status.collect", lambda paths: {"measured": {"transcripts": 1, "totals": totals}}
    )
    lines = loop_summary.usage_lines(ProjectPaths(project))
    assert lines == [
        "- Input tokens: 1200, output tokens: 300",
        "- Estimated cost: USD 0.0123, 2 messages without a price",
    ]

    def broken(paths: ProjectPaths) -> JSONDict:
        raise ValueError("unreadable")

    monkeypatch.setattr("jotta.commands.status.collect", broken)
    assert loop_summary.usage_lines(ProjectPaths(project)) == [
        "No transcript was found, so the run has no measured usage."
    ]


def test_the_command_validates_and_prints_the_state(
    synced: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = ["--root", str(synced), "loop"]
    assert jotta([*root, "--profile", "quick"]) == 2
    assert "unknown profile quick" in capsys.readouterr().out
    assert jotta([*root, "--gate", "nightly"]) == 2
    assert "unknown quality profile nightly" in capsys.readouterr().out
    assert jotta([*root, "--wave", "9"]) == 2
    assert "no task belongs to wave 9" in capsys.readouterr().out

    seen: list[argparse.Namespace] = []

    def fake_run(self: loop.Loop, *, skip_init: bool = False) -> tuple[JSONDict, int]:
        options = {"retries": self.retries, "wave": self.wave, "limit": self.max_iterations, "qa": self.final_qa}
        seen.append(argparse.Namespace(skip_init=skip_init, **options))
        return {"status": "completed"}, 0

    monkeypatch.setattr(loop.Loop, "run", fake_run)
    flags = ["--skip-init", "--retries", "1", "--wave", "1", "--max-iterations", "5", "--no-final-qa"]
    assert jotta([*root, *flags, "--agent-arg=--verbose"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "completed"}
    assert vars(seen[0]) == {"skip_init": True, "retries": 1, "wave": 1, "limit": 5, "qa": False}


SERVE = f"{PYTHON} -m http.server {{port}} --bind 127.0.0.1 --directory site"
CRASH_APP = f"{PYTHON} -c \"import sys; print('Error: cannot bind the database'); sys.exit(4)\""

# A final QA reviewer that navigates the running app: it fetches the URL from its prompt and records the UI
# criterion as checked, passing only when the page shows the task list.
UI_REVIEWER = r"""
import json, re, sys, urllib.request
from collections.abc import Iterator
from pathlib import Path

prompt = sys.stdin.read()
Path(sys.argv[1]).write_text(prompt)
review = Path(re.search(r"Write your result as JSON to (\S+) with", prompt).group(1))
review.parent.mkdir(parents=True, exist_ok=True)
url = re.search(r"The app is running at (\S+), started", prompt).group(1)
html = urllib.request.urlopen(url, timeout=5).read().decode()
shown = "<h1>Task list</h1>" in html
check = {"criterion": "the home page lists the tasks", "steps": ["open " + url],
         "result": "passed" if shown else "failed", "evidence": html[:80]}
findings = [] if shown else [{"file": "site/index.html", "reason": "no task list"}]
verdict = "approved" if shown else "changes-requested"
review.write_text(json.dumps({"verdict": verdict, "blocking_findings": findings, "ui_checks": [check]}))
"""


@pytest.fixture
def with_app(synced: Path) -> Iterator[Path]:
    """The synced project serving a static site with app.start; every app is stopped afterwards."""
    config = synced / ".jotta" / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("  start: null", f"  start: {SERVE}"), "utf-8")
    (synced / "site").mkdir()
    (synced / "site" / "index.html").write_text("<h1>Task list</h1><ul><li>Buy milk</li></ul>\n", "utf-8")
    yield synced
    app_runner.stop(ProjectPaths(synced))


def ui_loop(project: Path, folder: Path) -> tuple[loop.Loop, list[list[str]]]:
    """A loop whose implementers are scripted and whose final QA reviewer navigates the app."""
    implementer = scripted(folder, [])
    reviewer = folder / "reviewer.py"
    reviewer.write_text(UI_REVIEWER, encoding="utf-8")
    extras: list[list[str]] = []

    def command(agent: str, model: str | None, extra: list[str]) -> list[str]:
        if len(calls(folder)) < 3:
            return implementer(agent, model, extra)
        extras.append(extra)
        return [sys.executable, str(reviewer), str(folder / "review-prompt.txt")]

    return new_loop(project, command), extras


def test_the_final_qa_checks_a_ui_criterion_in_the_running_app(with_app: Path, tmp_path: Path) -> None:
    the_loop, extras = ui_loop(with_app, tmp_path)
    state, code = the_loop.run(skip_init=True)
    assert (code, state["status"]) == (0, "completed"), state["stop_reason"]
    review = state["scope_checks"]["final_qa"]
    assert (review["verdict"], review["ui_checks"]) == ("approved", {"total": 1, "failed": 0})
    assert (review["app"]["status"], review["app"]["browser"]) == ("running", "playwright")
    assert review["app"]["log"] == ".jotta/runtime/logs/app/product-final-qa.log"
    assert extras[0][0] == "--mcp-config" and "mcp__playwright" in extras[0]
    prompt = (tmp_path / "review-prompt.txt").read_text(encoding="utf-8")
    assert "Use the `playwright` browser tools to navigate it" in prompt
    assert app_runner.load_registry(ProjectPaths(with_app)) == {}


def test_a_failed_ui_check_fails_the_scope(with_app: Path, tmp_path: Path) -> None:
    (with_app / "site" / "index.html").write_text("<p>Coming soon</p>\n", encoding="utf-8")
    config = with_app / ".jotta" / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("browser: playwright", "browser: none"), "utf-8")
    the_loop, extras = ui_loop(with_app, tmp_path)
    state, code = the_loop.run(skip_init=True)
    assert (code, state["status"]) == (1, "failed")
    review = state["scope_checks"]["final_qa"]
    assert (review["verdict"], review["ui_checks"]) == ("changes-requested", {"total": 1, "failed": 1})
    assert extras == [[]]
    assert "No browser tool is configured" in (tmp_path / "review-prompt.txt").read_text(encoding="utf-8")


def test_an_app_that_cannot_start_is_reported_to_the_reviewer(with_app: Path, tmp_path: Path) -> None:
    config = with_app / ".jotta" / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace(SERVE, CRASH_APP), "utf-8")
    state, _code = new_loop(with_app, scripted(tmp_path, [])).run(skip_init=True)
    assert state["scope_checks"]["final_qa"]["app"]["status"] == "failed"
    prompt = calls(tmp_path)[-1]["prompt"]
    assert "The loop could not start the app with app.start" in prompt
    assert "Error: cannot bind the database" in prompt
