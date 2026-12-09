"""The ``jotta loop`` command: work through the ready tasks, one fresh agent session per attempt.

The loop runs outside the agent. It starts with ``jotta session start``, so it builds only on a verified project.
Each iteration picks the next ready task of the scope, a wave or the whole product, runs ``jotta prepare`` and
launches the agent unattended in a new process, so every attempt starts from a fresh context. When the agent stops,
the loop runs the quality gate itself, from the pinned gates the agent cannot weaken, and records the result with
``jotta checkpoint``.

A failed attempt is recorded in the task's evidence and in the loop state, and the next attempt receives the failure
in its prompt. The loop stops on an iteration or task limit, the budget, a task that fails every retry, an agent that
cannot start, or a refused ``prepare``. A task blocked on a human gate is set aside while independent tasks go on,
and stops the loop once nothing else is ready. When the whole scope is done, the loop runs the ``full`` profile and
a read-only final QA review. The state is kept in ``.jotta/runtime/state/loop.json``, a summary for people in
``loop-summary.md`` next to it, and each agent run's output in ``.jotta/runtime/logs/loop/``.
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
from jotta.commands import loop_summary as summary
from jotta.commands import session
from jotta.commands.run import DONE_STATUSES, PROFILES
from jotta.core.config import section
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, default_tasks, load_json, now, print_json, write_json_atomic
from jotta.evals.runner import Execution
from jotta.hooks.policy import load_gates
from jotta.isolation import devcontainer
from jotta.quality import app as app_runner
from jotta.quality.runner import execute_profile

AGENTS = ("claude", "codex")
DEFAULT_RETRIES = 3
DEFAULT_TIMEOUT = 3600.0
DEFAULT_GATE = "smoke"
SUMMARY_LINES = 20
READY_STATUSES = {"ready", "pending", "in-progress"}
FINISHED = {"completed", "limit"}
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


def orchestration(paths: ProjectPaths) -> dict[str, str]:
    return section(paths, "orchestration")


def config_retries(paths: ProjectPaths) -> int:
    """``orchestration.implementation_retries`` from ``config.yaml``, or 3."""
    try:
        return max(0, int(orchestration(paths).get("implementation_retries", DEFAULT_RETRIES)))
    except ValueError:
        return DEFAULT_RETRIES


def continue_when_blocked(paths: ProjectPaths) -> bool:
    """``orchestration.continue_independent_features_when_blocked`` from ``config.yaml``, on unless set to false."""
    return orchestration(paths).get("continue_independent_features_when_blocked", "true").lower() != "false"


def gate_for(gates: JSONDict, profile: str) -> str:
    """The profile the Stop hook requires for ``profile``, which the loop also runs after each attempt.

    When that profile has no commands, the loop runs ``smoke``, so an empty profile never vouches for a task.
    """
    required = ((gates.get("completion") or {}).get("profiles") or {}).get(profile)
    return str(required) if required and (gates.get("profiles") or {}).get(required) else DEFAULT_GATE


def scope_tasks(paths: ProjectPaths, wave: int | None) -> list[JSONDict]:
    """The tasks of ``wave``, or every task when no wave is given."""
    tasks: list[JSONDict] = load_json(paths.tasks, default_tasks()).get("tasks", [])
    return [task for task in tasks if wave is None or task.get("wave") == wave]


def next_task(paths: ProjectPaths, wave: int | None = None) -> JSONDict | None:
    """The first task of the scope, by priority and then PRD order, that is not done, blocked or failed and whose
    dependencies are done."""
    tasks = load_json(paths.tasks, default_tasks()).get("tasks", [])
    done = {task.get("id") for task in tasks if task.get("status") in DONE_STATUSES}
    ready = [
        task
        for task in scope_tasks(paths, wave)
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


def refusal(prepared: JSONDict) -> str:
    """How the loop stops when ``prepare`` refuses: ``budget`` for the budget guard, ``blocked`` otherwise."""
    return "budget" if "budget" in prepared else "blocked"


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


def app_lines(app: JSONDict | None) -> list[str]:
    """What the reviewer learns about the app the loop started for it, if any."""
    if app is None:
        return []
    if app.get("status") != "running":
        return [
            "",
            f"The loop could not start the app with app.start: {app.get('error')}. Its log is {app.get('log')}:",
            *(f"    {line}" for line in app.get("output", [])),
            "A UI acceptance criterion that needs the running app cannot pass; report it as a blocking finding.",
        ]
    browser = app.get("browser")
    navigate = (
        f"Use the `{browser}` browser tools to navigate it"
        if browser and browser != "none"
        else "No browser tool is configured (app.browser is none), so fetch its pages"
    )
    return [
        "",
        f"The app is running at {app.get('url')}, started by the loop with app.start; its log is {app.get('log')}.",
        f"For each acceptance criterion about the UI, verify it in the running app. {navigate} and exercise the "
        "behavior the criterion describes. Open the app log only when a check fails.",
        "Record each UI check in `ui_checks` as {`criterion`, `steps`, `result` (`passed` or `failed`), `evidence`}; "
        "a failed UI check is a blocking finding. Leave `ui_checks` empty when no criterion is about the UI.",
    ]


def review_prompt(
    scope: str, tasks: list[str], prepared: JSONDict, full: JSONDict, review: str, app: JSONDict | None = None
) -> str:
    """What the final QA reviewer receives at the end of the scope."""
    return "\n".join(
        [
            "You are the final QA reviewer of `jotta loop`, in a fresh session. Nobody will answer questions.",
            "",
            f"Review: {scope}, tasks {', '.join(tasks)}",
            f"Context packet: {prepared.get('context_packet')}",
            f"Quality evidence: the `full` profile {full['status']} ({full.get('receipt')}); each task's gate receipt "
            "is in its evidence in .jotta/runtime/state/tasks.json.",
            "",
            "Follow .jotta/skills/final-qa/SKILL.md and the qa-reviewer role. Review the changed files against the "
            "acceptance criteria of these tasks. Do not edit code, commit or change the task state.",
            *app_lines(app),
            "",
            f"Write your result as JSON to {review} with `verdict` (`approved` or `changes-requested`), "
            "`blocking_findings`, `important_findings`, `suggestions`, `ui_checks`, `evidence` and `logs_opened`, "
            "then stop.",
            "",
        ]
    )


class Loop:
    """One run of ``jotta loop``; its state and summary are saved after every step."""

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
        wave: int | None = None,
        max_iterations: int | None = None,
        final_qa: bool = True,
        continue_blocked: bool = True,
        command_for: CommandFor = agent_command,
        launcher: Launcher = launch,
    ) -> None:
        self.paths = paths
        self.agent, self.model, self.profile, self.gate = agent, model, profile, gate
        self.retries, self.timeout, self.max_tasks, self.agent_args = retries, timeout, max_tasks, agent_args
        self.wave, self.max_iterations, self.final_qa = wave, max_iterations, final_qa
        self.continue_blocked = continue_blocked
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
            "container": devcontainer.inside(),
            "wave": wave,
            "retries": retries,
            "max_tasks": max_tasks,
            "max_iterations": max_iterations,
            "iterations": 0,
            "completed": [],
            "blocked": [],
            "attempts": [],
            "scope_checks": None,
            "stop_reason": None,
            "summary": paths.relative(paths.state / "loop-summary.md"),
        }

    @property
    def scope(self) -> str:
        return f"wave {self.wave}" if self.wave is not None else "the product"

    def save(self) -> None:
        write_json_atomic(self.paths.state / "loop.json", self.state)

    def stop(self, status: str, reason: str) -> tuple[JSONDict, int]:
        self.state.update({"status": status, "stop_reason": reason, "finished_at": now()})
        self.save()
        summary.write(self.paths, self.state)
        return self.state, EXIT_DONE if status in FINISHED else EXIT_STOPPED

    def run(self, *, skip_init: bool = False) -> tuple[JSONDict, int]:
        self.save()
        report, code = session.start(self.paths, skip_init=skip_init)
        self.state["session"] = {"status": report["status"], "smoke": report["smoke"].get("receipt")}
        if code != 0:
            return self.stop("red", report["instruction"])
        while self.max_tasks is None or len(self.state["completed"]) < self.max_tasks:
            task = next_task(self.paths, self.wave)
            if task is None:
                return self.close_scope()
            status, reason = self.work_on(task)
            if status == "gate" and self.continue_blocked:
                self.state["blocked"].append({"task": task["id"], "reason": reason})
                self.save()
                continue
            if status != "completed":
                return self.stop("blocked" if status == "gate" else status, reason)
        return self.stop("limit", f"reached --max-tasks {self.max_tasks}")

    def record(self, entry: JSONDict) -> None:
        self.state["attempts"].append({"at": now(), **entry})
        self.save()

    def work_on(self, task: JSONDict) -> tuple[str, str]:
        """Attempt ``task`` until it passes the gate, blocks, runs out of retries or reaches the iteration limit.

        Returns ``completed``, ``gate`` for a human gate, ``blocked``, ``budget``, ``limit`` or ``failed``, and why.
        """
        task_id = str(task["id"])
        attempts = self.retries + 1
        failure: JSONDict | None = None
        for attempt in range(1, attempts + 1):
            if self.max_iterations is not None and self.state["iterations"] >= self.max_iterations:
                return "limit", f"reached --max-iterations {self.max_iterations} during {task_id}"
            entry: JSONDict = {"task": task_id, "attempt": attempt}
            prepare_args = ["--profile", self.profile, "--interaction", "autonomous", "--destination", "local"]
            code, prepared = call(self.paths, "prepare", task_id, *prepare_args)
            if code != 0:
                reason = f"jotta prepare {task_id} stopped: {json.dumps(prepared, ensure_ascii=False)}"
                self.record({**entry, "outcome": "blocked", "reason": reason})
                return refusal(prepared), reason
            gate = self.gate or gate_for(load_gates(self.paths, None), str(prepared.get("profile") or self.profile))
            model = self.model or (prepared.get("model_route") or {}).get("model")
            prompt = prompt_for(task, prepared, gate, attempt, attempts, failure)
            log = self.logs / f"{re.sub(r'[^A-Za-z0-9-]+', '-', task_id)}-{attempt}.log"
            self.state["iterations"] += 1
            execution = self.launcher(
                self.command_for(self.agent, model, self.agent_args), prompt, self.paths.root, log, self.timeout
            )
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
                return "gate", f"{task_id} is blocked: {blocker}"
            failure = self.check(gate, execution, status, entry)
            if failure is None:
                evidence = f"jotta loop: the `{gate}` gate passed ({entry['receipt']})"
                code, result = call(
                    self.paths, "checkpoint", "--task", task_id, "--status", "completed", "--evidence", evidence
                )
                self.state["completed"].append(task_id)
                self.record({**entry, "outcome": "completed"})
                if code != 0:
                    return "budget", f"the budget guard stopped the run after {task_id}: {result.get('budget')}"
                return "completed", ""
            self.record({**entry, "outcome": "failed", "reason": failure["reason"]})
            if failure.get("fatal"):
                return "failed", f"{failure['reason']}; the loop cannot go on"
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
        if execution.exit_code is None:
            return {"reason": f"the agent command could not start; see {entry['log']}", "fatal": True}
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

    def close_scope(self) -> tuple[JSONDict, int]:
        """No task is ready: stop on what blocks the scope, or check the finished scope with ``full`` and final QA."""
        tasks = scope_tasks(self.paths, self.wave)
        if self.state["blocked"]:
            gates = "; ".join(item["reason"] for item in self.state["blocked"])
            return self.stop("blocked", f"no other task of {self.scope} is ready, and {gates}")
        still_open = [
            f"{task['id']} ({task.get('status')})" for task in tasks if task.get("status") not in DONE_STATUSES
        ]
        if still_open:
            return self.stop("blocked", f"no task of {self.scope} is ready; still open: {', '.join(still_open)}")
        checks: JSONDict = {}
        self.state["scope_checks"] = checks
        result, code = execute_profile(self.paths, "full", SUMMARY_LINES, load_gates(self.paths, None))
        checks["full"] = {"status": result["status"], "receipt": result.get("receipt")}
        self.save()
        if code != 0:
            checks["full"]["output"] = session.failing_lines(result)
            return self.stop("failed", f"the `full` gate {result['status']} at the end of {self.scope}")
        verdict = "skipped"
        if self.final_qa:
            review = self.final_review([str(task["id"]) for task in tasks], checks["full"])
            checks["final_qa"] = review
            self.save()
            if review.get("stop"):
                return self.stop(review["stop"], review["reason"])
            verdict = review["verdict"]
            if verdict != "approved":
                return self.stop("failed", f"the final QA of {self.scope} returned {verdict}: {review['reason']}")
        evidence = f"jotta loop: {self.scope} done, full {result['status']}, final QA {verdict}"
        call(self.paths, "finish", "--status", "completed-local", "--evidence", evidence)
        return self.stop("completed", f"{self.scope} is done: the `full` gate {result['status']}, final QA {verdict}")

    def final_review(self, tasks: list[str], full: JSONDict) -> JSONDict:
        """Launch the agent as the read-only final QA reviewer of the scope and read the verdict it wrote."""
        name = f"wave-{self.wave}" if self.wave is not None else "product"
        scope = "next-wave" if self.wave is not None else "product"
        prepare_args = ["--role", "qa-reviewer", "--scope", scope, "--profile", self.profile]
        code, prepared = call(self.paths, "prepare", name, *prepare_args, "--interaction", "autonomous")
        if code != 0:
            reason = f"jotta prepare {name} for the final QA stopped: {json.dumps(prepared, ensure_ascii=False)}"
            return {"verdict": None, "stop": refusal(prepared), "reason": reason}
        review = self.paths.runtime / "reviews" / f"{name}-final-qa.json"
        if review.exists():
            review.unlink()
        log = self.logs / f"{name}-final-qa.log"
        model = self.model or (prepared.get("model_route") or {}).get("model")
        app, extra = self.start_app(name)
        prompt = review_prompt(self.scope, tasks, prepared, full, self.paths.relative(review), app)
        try:
            execution = self.launcher(
                self.command_for(self.agent, model, [*self.agent_args, *extra]),
                prompt,
                self.paths.root,
                log,
                self.timeout,
            )
        finally:
            if app is not None and app.get("status") == "running":
                app_runner.stop(self.paths, [str(app["name"])])
        result: JSONDict = {
            "model": model,
            "exit_code": execution.exit_code,
            "timed_out": execution.timed_out,
            "log": self.paths.relative(log),
            "review": self.paths.relative(review),
        }
        if app is not None:
            result["app"] = {key: app.get(key) for key in ("status", "url", "log", "browser", "error")}
        try:
            data = load_json(review, {})
        except (OSError, ValueError):
            data = {}
        verdict = data.get("verdict") if isinstance(data, dict) else None
        if verdict is None:
            return {**result, "verdict": "missing", "reason": f"the reviewer wrote no verdict to {result['review']}"}
        blocking = data.get("blocking_findings") or []
        ui_checks = data.get("ui_checks") or []
        if isinstance(ui_checks, list):
            failed_ui = [check for check in ui_checks if not isinstance(check, dict) or check.get("result") != "passed"]
            result["ui_checks"] = {"total": len(ui_checks), "failed": len(failed_ui)}
        return {**result, "verdict": str(verdict), "reason": f"{len(blocking)} blocking findings in {result['review']}"}

    def start_app(self, name: str) -> tuple[JSONDict | None, list[str]]:
        """Start the app for the reviewer when ``app.start`` is set, with the arguments that give it a browser.

        Returns no app when ``app.start`` is not set, and no arguments when the app did not start.
        """
        config = app_runner.settings(self.paths)
        if config["start"] is None:
            return None, []
        app, _code = app_runner.start(self.paths, f"{name}-final-qa")
        app["browser"] = config["browser"]
        if app.get("status") != "running":
            return app, []
        return app, app_runner.browser_args(self.paths, self.agent, str(config["browser"]))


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
    if args.wave is not None and not scope_tasks(paths, args.wave):
        print(json.dumps({"status": "invalid", "error": f"no task belongs to wave {args.wave}"}))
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
        wave=args.wave,
        max_iterations=args.max_iterations,
        final_qa=not args.no_final_qa,
        continue_blocked=continue_when_blocked(paths),
    )
    state, code = loop.run(skip_init=args.skip_init)
    print_json(state)
    return code
