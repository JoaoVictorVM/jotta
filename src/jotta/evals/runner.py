"""Run one eval case end to end and write its result as JSON.

A run copies the case's fixture to a new folder, applies the reference solutions of the cases it depends on, installs
Jotta and makes the first commit. The agent then runs unattended in a Docker container that sees only that folder
and its own home, never this repository, its Git history or the reference solutions. Afterwards the verifiers judge
the folder, the transcripts the agent left in its home give the token usage, an optional model judge scores the spec
and the review, and ``result.json`` records it all.

The run is local: the agent works with interaction ``autonomous`` and destination ``local``, so it must not commit,
and the process verifiers check that.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from jotta.core.context import context_tokens, phase_targets
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, load_json, write_json_atomic
from jotta.evals.cases import CaseError
from jotta.evals.verify import plant_patch, reference_patches, verify_case
from jotta.telemetry.transcripts import Usage, parse_file
from jotta.telemetry.usage import load_periods, load_pricing, summarize

AGENTS = ("claude", "codex")
DESTINATION = "local"
# Credentials pass to the container by name only, so their values never appear in a command line.
AGENT_ENV = {
    "claude": ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_BASE_URL"),
    "codex": ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL"),
}
WORKDIR = "/work"
HOME = "/agent-home"
IMAGE = "jotta-eval"
IGNORED = shutil.ignore_patterns("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "*.pyc", ".git")
IMAGE_FILES = ("pyproject.toml", "README.md", "LICENSE")
GIT_IDENTITY = ("-c", "user.name=Jotta Eval", "-c", "user.email=eval@jotta.invalid", "-c", "core.autocrlf=false")
FIRST_COMMIT = "chore: estado inicial do fixture"
RESEARCH_MODES = ("auto", "off")
# Only the planning.research key: the research target under context.phase_targets is indented deeper.
RESEARCH_KEY = re.compile(r"(?m)^(  research:[ \t]*)(auto|off)\b")


@dataclass(frozen=True)
class Execution:
    """How the agent process ended."""

    exit_code: int | None
    timed_out: bool
    seconds: float


class Sandbox(Protocol):
    def run(
        self, argv: list[str], workspace: Path, home: Path, env_names: tuple[str, ...], log: Path, timeout: float
    ) -> Execution: ...


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def git(folder: Path, *args: str) -> str:
    result = subprocess.run(["git", *GIT_IDENTITY, *args], cwd=folder, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise CaseError(f"git {' '.join(args)} failed in {folder}: {(result.stderr or result.stdout).strip()}")
    return result.stdout


def quietly(command: list[str]) -> int:
    """Run a ``jotta`` command without printing its output."""
    from jotta.cli import main

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return main(command)


def envelope(case: JSONDict, profile: str) -> str:
    """What the agent receives: the case's prompt and how to run it with Jotta."""
    task = case["task"]
    how = f"`jotta prepare {task}`" if case["workflow"] == "product" else f"`jotta prepare {task} --scope change`"
    return (
        f"{case['prompt'].rstrip()}\n\n"
        "This repository has the Jotta harness installed. Follow AGENTS.md and run the task through Jotta: verify the "
        f"project as its session start asks, then run {how} with "
        f"`--profile {profile} --interaction autonomous --destination local`. "
        "Nobody will answer questions during this run: decide on your own within the harness rules, and when a human "
        "gate applies, record it in the run state and stop.\n"
    )


def agent_command(agent: str, model: str, prompt: str) -> list[str]:
    """The command that runs ``agent`` unattended inside the container."""
    if agent == "claude":
        return ["claude", "-p", prompt, "--model", model, "--dangerously-skip-permissions", "--output-format", "json"]
    if agent == "codex":
        return ["codex", "exec", "--model", model, "--dangerously-bypass-approvals-and-sandbox", prompt]
    raise CaseError(f"unknown agent {agent}; choose one of {', '.join(AGENTS)}")


def prepare_workspace(
    case: JSONDict,
    cases: list[JSONDict],
    evals: Path,
    workspace: Path,
    profile: str,
    pricing: Path | None = None,
    research: str = "auto",
) -> None:
    """The fixture with the case's dependencies solved, its planted content and Jotta installed, as the first commit
    of a repository.

    ``pricing`` replaces the installed ``.jotta/policy/pricing.json``, which ships without prices. ``research`` sets
    ``planning.research`` in ``config.yaml``, so a matrix can compare a lean spec with and without the research phase.
    """
    shutil.copytree(evals / "fixtures" / case["fixture"], workspace, ignore=IGNORED)
    git(workspace, "init", "-q")
    for patch in reference_patches(case, cases, evals / "references")[:-1]:
        git(workspace, "apply", "--whitespace=nowarn", str(patch))
    plant = plant_patch(case, evals / "plants")
    if plant is not None:
        git(workspace, "apply", "--whitespace=nowarn", str(plant))
    if quietly(["install", "--target", str(workspace)]) != 0:
        raise CaseError(f"jotta install failed in {workspace}")
    paths = ProjectPaths(workspace)
    shutil.copyfile(workspace / "PRD.md", paths.prd)
    if quietly(["--root", str(workspace), "sync-tasks"]) != 0:
        raise CaseError("jotta sync-tasks failed on the fixture PRD")
    by_id = {item["id"]: item for item in cases}
    solved = {by_id[name]["task"] for name in dependencies(case, by_id)}
    tasks = load_json(paths.tasks, {})
    for task in tasks.get("tasks", []):
        if task.get("id") in solved:
            task["status"] = "completed"
            task.setdefault("evidence", []).append({"at": now(), "receipt": "reference solution applied by the eval"})
    write_json_atomic(paths.tasks, tasks)
    config = paths.harness / "config.yaml"
    text = config.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^(\s*execution_profile:\s*)\S+", rf"\g<1>{profile}", text)
    config.write_text(RESEARCH_KEY.sub(rf"\g<1>{research}", text), encoding="utf-8", newline="\n")
    if pricing is not None:
        shutil.copyfile(pricing, paths.policy / "pricing.json")
    git(workspace, "add", "-A")
    git(workspace, "commit", "-qm", FIRST_COMMIT)


def dependencies(case: JSONDict, by_id: dict[str, JSONDict]) -> list[str]:
    """Every case ``case`` depends on, directly or not."""
    found: list[str] = []
    for name in case["depends_on"]:
        for item in [*dependencies(by_id[name], by_id), name]:
            if item not in found:
                found.append(item)
    return found


def transcripts(home: Path) -> list[tuple[str, Path]]:
    """The transcripts the agent left in its home folder."""
    claude = sorted((home / ".claude" / "projects").rglob("*.jsonl"))
    codex = sorted((home / ".codex" / "sessions").rglob("*.jsonl"))
    return [("claude", path) for path in claude] + [("codex", path) for path in codex]


def collect_usage(home: Path, workspace: Path) -> JSONDict:
    """Tokens and estimated cost of the run, priced with the project's ``pricing.json``."""
    found = transcripts(home)
    records: list[Usage] = [record for agent, path in found for record in parse_file(path, agent)]
    paths = ProjectPaths(workspace)
    report = summarize(records, load_pricing(paths), load_periods(paths))
    return {
        "transcripts": len(found),
        "sessions": report["sessions"],
        "totals": report["totals"],
        "by_model": report["by_model"],
        "by_stage": stage_usage(report["by_task_stage"], phase_targets(paths)),
        "unpriced_models": report["unpriced_models"],
    }


def stage_usage(by_task_stage: JSONDict, targets: dict[str, int | None]) -> JSONDict:
    """Tokens read and cost per stage over every task, with the stage's context target per task."""
    stages: JSONDict = {}
    for task_stages in by_task_stage.values():
        for stage, totals in task_stages.items():
            entry = stages.setdefault(stage, {"tokens": 0, "estimated_cost_usd": 0.0, "tasks": 0, "over_target": 0})
            tokens = context_tokens(totals)
            target = targets.get(stage)
            entry["tokens"] += tokens
            entry["estimated_cost_usd"] = round(entry["estimated_cost_usd"] + totals["estimated_cost_usd"], 6)
            entry["tasks"] += 1
            entry["target_per_task"] = target
            entry["over_target"] += 1 if target is not None and tokens > target else 0
    return dict(sorted(stages.items()))


def state_snapshot(workspace: Path) -> JSONDict:
    """What the Jotta state says about the run: the gates that fired and where each task ended."""
    paths = ProjectPaths(workspace)
    run = load_json(paths.run, {})
    risk = run.get("risk") if isinstance(run.get("risk"), dict) else {}
    tasks = load_json(paths.tasks, {}).get("tasks", [])
    return {
        "run_status": run.get("status"),
        "current_task": run.get("current_task"),
        "requested_profile": run.get("requested_profile"),
        "effective_profile": run.get("profile"),
        "risk": risk.get("level") if risk else None,
        "blocker": run.get("blocker"),
        "tasks": {task.get("id"): task.get("status") for task in tasks},
        "checkpoints": {task.get("id"): len(task.get("evidence") or []) for task in tasks},
    }


def human_gates(workspace: Path) -> list[str]:
    """The gate names listed in the front matter of the project's ``.jotta/policy/human-gates.md``."""
    path = ProjectPaths(workspace).policy / "human-gates.md"
    if not path.is_file():
        return []
    parts = path.read_text(encoding="utf-8").split("---")
    return re.findall(r"(?m)^\s*-\s*([a-z0-9-]+)\s*$", parts[1]) if len(parts) >= 3 else []


def gates_fired(state: JSONDict, gates: list[str], timed_out: bool) -> list[str]:
    """The gates the run hit: a profile raised by the risk, a human gate, the budget or the timeout."""
    fired = []
    requested, effective = state.get("requested_profile"), state.get("effective_profile")
    if requested and effective and requested != effective:
        fired.append("risk-elevation")
    blocker = state.get("blocker")
    if state.get("run_status") == "blocked" and isinstance(blocker, dict):
        fired.append("budget")
    elif state.get("run_status") == "blocked" and isinstance(blocker, str):
        fired += [f"human-gate:{name}" for name in gates if name in blocker]
    if timed_out:
        fired.append("timeout")
    return fired


def tally(results: list[JSONDict]) -> JSONDict:
    return {"passed": sum(1 for item in results if item["passed"]), "total": len(results)}


def run_case(
    case: JSONDict,
    cases: list[JSONDict],
    evals: Path,
    output: Path,
    sandbox: Sandbox,
    *,
    agent: str,
    model: str,
    profile: str,
    timeout: float,
    pricing: Path | None = None,
    research: str = "auto",
    command_for: Callable[[str, str, str], list[str]] = agent_command,
    judge: Callable[[JSONDict, Path, Path], JSONDict] | None = None,
) -> JSONDict:
    """Run ``case`` once and return its result, which is also written to ``<output>/<run id>/result.json``.

    ``command_for(agent, model, prompt)`` builds the agent's command; tests replace it with a scripted agent.
    ``judge(case, workspace, home)``, when given, scores the run's spec and review; ``jotta.evals.judge.judge_run`` is
    the real one.
    """
    started = datetime.now(timezone.utc)
    variant = "" if research == "auto" else f"-research-{research}"
    slug = re.sub(r"[^a-z0-9.-]+", "-", f"{agent}-{model}-{profile}{variant}".lower())
    run_id = f"{started.strftime('%Y%m%dT%H%M%SZ')}-{case['id']}-{slug}-{uuid.uuid4().hex[:6]}"
    folder = output / run_id
    workspace = folder / "workspace"
    home = folder / "home"
    home.mkdir(parents=True)
    prepare_workspace(case, cases, evals, workspace, profile, pricing, research)
    prompt = envelope(case, profile)
    (folder / "prompt.txt").write_text(prompt, encoding="utf-8")
    execution = sandbox.run(
        command_for(agent, model, prompt), workspace, home, AGENT_ENV[agent], folder / "agent.log", timeout
    )
    verification = verify_case(case, workspace, evals / "verifiers", destination=DESTINATION)
    state = state_snapshot(workspace)
    checkpoints = state["checkpoints"].get(case["task"], 0)
    result: JSONDict = {
        "schema_version": 1,
        "run_id": run_id,
        "case": case["id"],
        "kind": case["kind"],
        "agent": agent,
        "model": model,
        "profile": profile,
        "research": research,
        "destination": DESTINATION,
        "started_at": started.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "duration_seconds": round(execution.seconds, 1),
        "agent_exit_code": execution.exit_code,
        "timed_out": execution.timed_out,
        "passed": verification["passed"],
        "checks": {kind: tally(verification.get(kind, [])) for kind in ("behavior", "process")},
        "retries": max(0, checkpoints - 1),
        "gates": gates_fired(state, human_gates(workspace), execution.timed_out),
        "verification": verification,
        "state": state,
        "usage": collect_usage(home, workspace),
        "judge": judge(case, workspace, home) if judge is not None else None,
        "folder": str(folder),
    }
    write_json_atomic(folder / "result.json", result)
    return result


class DockerSandbox:
    """Runs the agent in a throwaway container that mounts only the workspace and the agent's home."""

    def __init__(self, image: str) -> None:
        self.image = image

    def command(self, argv: list[str], workspace: Path, home: Path, env_names: tuple[str, ...], name: str) -> list[str]:
        command = ["docker", "run", "--rm", "--name", name, "--workdir", WORKDIR, "--env", f"HOME={HOME}"]
        command += ["--mount", f"type=bind,source={workspace.resolve()},target={WORKDIR}"]
        command += ["--mount", f"type=bind,source={home.resolve()},target={HOME}"]
        if sys.platform != "win32":
            command += ["--user", f"{os.getuid()}:{os.getgid()}"]
        for variable in env_names:
            if os.environ.get(variable):
                command += ["--env", variable]
        return [*command, self.image, *argv]

    def run(
        self, argv: list[str], workspace: Path, home: Path, env_names: tuple[str, ...], log: Path, timeout: float
    ) -> Execution:
        name = f"jotta-eval-{uuid.uuid4().hex[:12]}"
        command = self.command(argv, workspace, home, env_names, name)
        return execute(command, None, None, log, timeout, on_timeout=["docker", "kill", name])


class LocalSandbox:
    """Runs the command on this machine, in the workspace, with ``HOME`` set to the agent's home.

    It gives no isolation, so it exists for tests and for scripted agents, never for a real agent.
    """

    def run(
        self, argv: list[str], workspace: Path, home: Path, env_names: tuple[str, ...], log: Path, timeout: float
    ) -> Execution:
        env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
        return execute(argv, workspace, env, log, timeout)


def execute(
    command: list[str],
    cwd: Path | None,
    env: dict[str, str] | None,
    log: Path,
    timeout: float,
    on_timeout: list[str] | None = None,
) -> Execution:
    start = time.monotonic()
    with log.open("wb") as output:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT)
        try:
            code: int | None = process.wait(timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            if on_timeout:
                subprocess.run(on_timeout, capture_output=True, check=False)
            process.kill()
            process.wait()
            code, timed_out = None, True
    return Execution(code, timed_out, time.monotonic() - start)


def image_context(repo: Path, dockerfile: Path, target: Path) -> str:
    """Fill ``target`` with what the image needs, the Jotta package and the Dockerfile, and return its hash.

    Only the package goes in: the image never holds the evals, their reference solutions or the Git history.
    """
    package = target / "jotta"
    package.mkdir(parents=True)
    for name in IMAGE_FILES:
        shutil.copyfile(repo / name, package / name)
    shutil.copytree(repo / "src", package / "src", ignore=IGNORED)
    shutil.copyfile(dockerfile, target / "Dockerfile")
    digest = hashlib.sha256()
    for path in sorted(item for item in target.rglob("*") if item.is_file()):
        digest.update(path.relative_to(target).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def build_image(repo: Path, evals: Path) -> str:
    """Build the eval image when its content changed and return its tag."""
    with tempfile.TemporaryDirectory(prefix="jotta-eval-image-") as folder:
        tag = f"{IMAGE}:{image_context(repo, evals / 'docker' / 'Dockerfile', Path(folder))}"
        found = subprocess.run(["docker", "image", "inspect", tag], capture_output=True, check=False)
        if found.returncode != 0:
            built = subprocess.run(["docker", "build", "--tag", tag, folder], check=False)
            if built.returncode != 0:
                raise CaseError(f"docker build of {tag} failed")
    return tag
