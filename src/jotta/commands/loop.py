"""The ``jotta loop`` command: work through the ready tasks, one fresh agent session per attempt.

The loop runs outside the agent. It starts with ``jotta session start``, so it builds only on a verified project.
Each iteration picks the next ready task, runs ``jotta prepare`` and launches the agent unattended in a new process,
so every attempt starts from a fresh context. When the agent stops, the loop runs the quality gate itself, from the
pinned gates the agent cannot weaken, and records the result with ``jotta checkpoint``.

A failed attempt is recorded in the task's evidence and in the loop state, and the next attempt receives the failure
in its prompt. After ``orchestration.implementation_retries`` retries the task is marked ``failed`` and the loop
stops. A task the agent blocks on a human gate also stops the loop. The state of the loop is kept in
``.jotta/runtime/state/loop.json`` and each attempt's output in ``.jotta/runtime/logs/loop/``.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from jotta.adapters.permissions import active_profile
from jotta.commands import session
from jotta.commands.run import DONE_STATUSES, PROFILES
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, default_tasks, load_json, now, print_json, write_json_atomic
from jotta.evals.runner import Execution
from jotta.hooks.policy import load_gates
from jotta.quality.runner import execute_profile
from jotta.telemetry.otel import yaml_section

AGENTS = ("claude", "codex")
DEFAULT_RETRIES = 3
DEFAULT_TIMEOUT = 3600.0
DEFAULT_GATE = "smoke"
SUMMARY_LINES = 20
READY_STATUSES = {"ready", "pending", "in-progress"}
EXIT_DONE = 0
EXIT_STOPPED = 1
EXIT_INVALID = 2

CommandFor = Callable[[str, "str | None", list[str]], list[str]]
Launcher = Callable[[list[str], str, Path, Path, float], Execution]


def agent_command(agent: str, model: str | None, extra: list[str]) -> list[str]:
    """The command that runs ``agent`` unattended with the project's own permissions, reading the prompt from stdin.

    The prompt goes through stdin because a Windows ``.cmd`` shim, as npm installs, cuts an argument at a newline.
    """
    chosen = ["--model", model] if model else []
    if agent == "claude":
        return ["claude", "-p", *chosen, "--output-format", "json", *extra]
    if agent == "codex":
        return ["codex", "exec", "--full-auto", *chosen, *extra, "-"]
    raise ValueError(f"unknown agent {agent}; choose one of {', '.join(AGENTS)}")


def launch(argv: list[str], prompt: str, root: Path, log: Path, timeout: float) -> Execution:
    """Run the agent in the project folder with ``prompt`` on stdin and its output in ``log``."""
    log.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    with log.open("wb") as output:
        try:
            process = subprocess.Popen(
                [shutil.which(argv[0]) or argv[0], *argv[1:]],
                cwd=root,
                env=dict(os.environ),
                stdin=subprocess.PIPE,
                stdout=output,
                stderr=subprocess.STDOUT,
            )
        except OSError as exc:
            output.write(f"could not start {argv[0]}: {exc}\n".encode())
            return Execution(None, False, 0.0)
        try:
            process.communicate(prompt.encode("utf-8"), timeout=timeout)
            code: int | None = process.returncode
            timed_out = False
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            code, timed_out = None, True
    return Execution(code, timed_out, time.monotonic() - started)


def config_retries(paths: ProjectPaths) -> int:
    """``orchestration.implementation_retries`` from ``config.yaml``, or 3."""
    config = paths.harness / "config.yaml"
    text = config.read_text(encoding="utf-8") if config.is_file() else ""
    try:
        return max(0, int(yaml_section(text, "orchestration").get("implementation_retries", DEFAULT_RETRIES)))
    except ValueError:
        return DEFAULT_RETRIES


def gate_for(gates: JSONDict, profile: str) -> str:
    """The profile the Stop hook requires for ``profile``, which the loop also runs after each attempt.

    When that profile has no commands, the loop runs ``smoke``, so an empty profile never vouches for a task.
    """
    required = ((gates.get("completion") or {}).get("profiles") or {}).get(profile)
    return str(required) if required and (gates.get("profiles") or {}).get(required) else DEFAULT_GATE


def next_task(paths: ProjectPaths) -> JSONDict | None:
    """The first task, by priority and then PRD order, that is not done, blocked or failed and whose dependencies are
    done."""
    tasks = load_json(paths.tasks, default_tasks()).get("tasks", [])
    done = {task.get("id") for task in tasks if task.get("status") in DONE_STATUSES}
    ready = [
        task
        for task in tasks
        if task.get("status") in READY_STATUSES and all(dep in done for dep in task.get("dependencies", []))
    ]
    ready.sort(key=lambda task: (task.get("priority") is None, task.get("priority") or 0))
    return ready[0] if ready else None


def call(paths: ProjectPaths, *args: str) -> tuple[int, JSONDict]:
    """Run a ``jotta`` command in this process and return its exit code and the JSON it printed."""
    from jotta.cli import main

    output = io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
        try:
            code = main(["--root", str(paths.root), *args])
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else EXIT_INVALID
    text = output.getvalue()
    try:
        data = json.loads(text[text.index("{") :]) if "{" in text else {}
    except json.JSONDecodeError:
        data = {"output": text.strip()}
    return code, data if isinstance(data, dict) else {}


def task_status(paths: ProjectPaths, task_id: str) -> str | None:
    tasks = load_json(paths.tasks, default_tasks()).get("tasks", [])
    return next((task.get("status") for task in tasks if task.get("id") == task_id), None)


def prompt_for(
    task: JSONDict, prepared: JSONDict, gate: str, attempt: int, attempts: int, failure: JSONDict | None
) -> str:
    """What the agent receives: the prepared task, how to finish it and, on a retry, why the last attempt failed."""
    lines = [
        "You are running unattended inside `jotta loop`, in a fresh session. Nobody will answer questions: decide on "
        "your own within the harness rules.",
        "",
        f"Task: {task['id']} {task.get('name', '')}".rstrip(),
        f"Context packet: {prepared.get('context_packet')}",
        f"Profile: {prepared.get('profile')}, interaction autonomous, destination local.",
        "",
        "`jotta prepare` already ran for this task. Follow AGENTS.md and implement only this task:",
        "- read the context packet and the spec and plan it points to;",
        "- do not prepare or change other tasks, and do not commit;",
        "- run the quality gates, and when the task is done and they pass, record it with "
        '`jotta checkpoint --status completed --evidence "<what verifies it>"`;',
        '- when a human gate applies, record it with `jotta checkpoint --status blocked --blocker "<gate>: <reason>"` '
        "and stop.",
        "",
        f"When you stop, the loop runs the `{gate}` quality gate itself and retries the task if it fails.",
    ]
    if failure is not None:
        lines += [
            "",
            f"This is attempt {attempt} of {attempts}. The previous attempt failed: {failure['reason']}",
            *([f"    {line}" for line in failure.get("output", [])]),
            "Start from the files as the previous attempt left them.",
        ]
    return "\n".join(lines) + "\n"


class Loop:
    """One run of ``jotta loop``; its state is saved after every step."""

    def __init__(
        self,
        paths: ProjectPaths,
        *,
        agent: str,
        model: str | None,
        profile: str,
        retries: int,
        gate: str | None,
        timeout: float,
        max_tasks: int | None,
        agent_args: list[str],
        command_for: CommandFor = agent_command,
        launcher: Launcher = launch,
    ) -> None:
        self.paths = paths
        self.agent, self.model, self.profile, self.gate = agent, model, profile, gate
        self.retries, self.timeout, self.max_tasks, self.agent_args = retries, timeout, max_tasks, agent_args
        self.command_for, self.launcher = command_for, launcher
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.logs = paths.runtime / "logs" / "loop" / stamp
        self.state: JSONDict = {
            "schema_version": 1,
            "loop_id": f"loop-{stamp}",
            "status": "running",
            "started_at": now(),
            "finished_at": None,
            "agent": agent,
            "model": model,
            "profile": profile,
            "retries": retries,
            "max_tasks": max_tasks,
            "completed": [],
            "attempts": [],
            "stop_reason": None,
        }

    @property
    def state_path(self) -> Path:
        return self.paths.state / "loop.json"

    def save(self) -> None:
        write_json_atomic(self.state_path, self.state)

    def stop(self, status: str, reason: str) -> tuple[JSONDict, int]:
        self.state.update({"status": status, "stop_reason": reason, "finished_at": now()})
        self.save()
        return self.state, EXIT_DONE if status == "completed" else EXIT_STOPPED

    def run(self, *, skip_init: bool = False) -> tuple[JSONDict, int]:
        self.save()
        report, code = session.start(self.paths, skip_init=skip_init)
        self.state["session"] = {"status": report["status"], "smoke": report["smoke"].get("receipt")}
        if code != 0:
            return self.stop("red", report["instruction"])
        while self.max_tasks is None or len(self.state["completed"]) < self.max_tasks:
            task = next_task(self.paths)
            if task is None:
                return self.stop("completed", "no task is ready")
            status, reason = self.work_on(task)
            if status != "completed":
                return self.stop(status, reason)
        return self.stop("completed", f"reached --max-tasks {self.max_tasks}")

    def record(self, entry: JSONDict) -> None:
        self.state["attempts"].append({"at": now(), **entry})
        self.save()

    def work_on(self, task: JSONDict) -> tuple[str, str]:
        """Attempt ``task`` until it passes the gate, blocks or runs out of retries."""
        task_id = str(task["id"])
        attempts = self.retries + 1
        failure: JSONDict | None = None
        for attempt in range(1, attempts + 1):
            entry: JSONDict = {"task": task_id, "attempt": attempt}
            prepare_args = ["--profile", self.profile, "--interaction", "autonomous", "--destination", "local"]
            code, prepared = call(self.paths, "prepare", task_id, *prepare_args)
            if code != 0:
                reason = f"jotta prepare {task_id} stopped: {json.dumps(prepared, ensure_ascii=False)}"
                self.record({**entry, "outcome": "blocked", "reason": reason})
                return "blocked", reason
            gate = self.gate or gate_for(load_gates(self.paths, None), str(prepared.get("profile") or self.profile))
            model = self.model or (prepared.get("model_route") or {}).get("model")
            prompt = prompt_for(task, prepared, gate, attempt, attempts, failure)
            log = self.logs / f"{re.sub(r'[^A-Za-z0-9-]+', '-', task_id)}-{attempt}.log"
            argv = self.command_for(self.agent, model, self.agent_args)
            execution = self.launcher(argv, prompt, self.paths.root, log, self.timeout)
            entry.update(
                {
                    "model": model,
                    "exit_code": execution.exit_code,
                    "timed_out": execution.timed_out,
                    "seconds": round(execution.seconds, 1),
                    "log": self.paths.relative(log),
                }
            )
            status = task_status(self.paths, task_id)
            if status == "blocked":
                blocker = load_json(self.paths.run, {}).get("blocker") or "the agent blocked the task"
                self.record({**entry, "outcome": "blocked", "reason": blocker})
                return "blocked", f"{task_id} is blocked: {blocker}"
            failure = self.check(gate, execution, status, entry)
            if failure is None:
                evidence = f"jotta loop: the `{gate}` gate passed ({entry['receipt']})"
                code, result = call(
                    self.paths, "checkpoint", "--task", task_id, "--status", "completed", "--evidence", evidence
                )
                self.state["completed"].append(task_id)
                self.record({**entry, "outcome": "completed"})
                if code != 0:
                    return "blocked", f"the budget guard stopped the run after {task_id}: {result.get('budget')}"
                return "completed", ""
            self.record({**entry, "outcome": "failed", "reason": failure["reason"]})
            last = attempt == attempts
            evidence = f"jotta loop attempt {attempt} of {attempts} failed: {failure['reason']}"
            checkpoint = ["--task", task_id, "--status", "failed" if last else "in-progress", "--evidence", evidence]
            call(self.paths, "checkpoint", *checkpoint, *(["--blocker", evidence] if last else []))
        reason = failure["reason"] if failure else "no attempt ran"
        return "failed", f"{task_id} failed {attempts} attempts; the last one: {reason}"

    def check(self, gate: str, execution: Execution, status: str | None, entry: JSONDict) -> JSONDict | None:
        """Why the attempt failed, or ``None`` when the agent finished the task and the gate passed."""
        if execution.timed_out:
            return {"reason": f"the agent ran out of time after {self.timeout:g} seconds"}
        if execution.exit_code != 0:
            return {"reason": f"the agent exited with code {execution.exit_code}; see {entry['log']}"}
        if status not in DONE_STATUSES:
            return {"reason": "the agent stopped without recording the task as completed with `jotta checkpoint`"}
        result, code = execute_profile(self.paths, gate, SUMMARY_LINES, load_gates(self.paths, None))
        entry["gate"] = {"profile": gate, "status": result["status"], "receipt": result.get("receipt")}
        entry["receipt"] = result.get("receipt")
        if code != 0:
            return {"reason": f"the `{gate}` gate {result['status']}", "output": session.failing_lines(result)}
        return None


def run(paths: ProjectPaths, args: argparse.Namespace) -> int:
    """Dispatch ``jotta loop``."""
    profile = args.profile or active_profile(paths)
    if profile not in PROFILES:
        print(json.dumps({"status": "invalid", "error": f"unknown profile {profile}"}))
        return EXIT_INVALID
    gates = load_gates(paths, None)
    if args.gate and args.gate not in (gates.get("profiles") or {}):
        print(json.dumps({"status": "invalid", "error": f"unknown quality profile {args.gate}"}))
        return EXIT_INVALID
    loop = Loop(
        paths,
        agent=args.agent,
        model=args.model,
        profile=profile,
        retries=config_retries(paths) if args.retries is None else max(0, args.retries),
        gate=args.gate,
        timeout=args.timeout,
        max_tasks=args.max_tasks,
        agent_args=args.agent_arg,
    )
    state, code = loop.run(skip_init=args.skip_init)
    print_json(state)
    return code
