"""The ``jotta session start`` command: begin a session from a verified state.

It runs the project's init script, runs the ``smoke`` quality profile, and reads the progress and the recent Git
log. When the init or the smoke fails, the next action is to fix the project before any new task. The report is
saved to ``.jotta/runtime/state/session.json`` and, through the ``SessionStart`` hook, reaches the agent as context.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import time
from collections import Counter
from datetime import datetime, timezone

from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, load_json, now, print_json, write_json_atomic
from jotta.memory import learnings
from jotta.quality import init_script
from jotta.quality.runner import compact, execute_profile

EXIT_GREEN = 0
EXIT_RED = 1
SUMMARY_LINES = 20
LOG_COMMITS = 10
INIT_TIMEOUT = 600.0
NEXT_ACTIONS = {
    "continue": "The project is verified. Continue with the next task.",
    "fix-project": (
        "The project is broken. Before any new task, fix it until the init script and `jotta quality smoke` pass, "
        "and do not build on top of the failure."
    ),
    "configure-smoke": (
        "The smoke profile has no commands, so the project state is not verified. "
        "Configure it with `jotta detect-stack` or in the quality gates before relying on it."
    ),
}


def init_command(paths: ProjectPaths) -> list[str] | None:
    """The command that runs the init script of this platform, or ``None`` when the script does not exist."""
    shell, powershell = init_script.script_paths(paths)
    if os.name == "nt":
        if not powershell.is_file():
            return None
        return ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(powershell)]
    return ["sh", str(shell)] if shell.is_file() else None


def run_init(paths: ProjectPaths, timeout: float = INIT_TIMEOUT) -> JSONDict:
    """Run the init script and keep its full output in a log, returning a compact result."""
    command = init_command(paths)
    if command is None:
        return {"status": "skipped", "reason": "no init script; run `jotta detect-stack` to create one"}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    log = paths.runtime / "logs" / stamp / "init.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    try:
        process = subprocess.run(command, cwd=paths.root, text=True, capture_output=True, check=False, timeout=timeout)
        output, code, status = (process.stdout or "") + (process.stderr or ""), process.returncode, None
    except subprocess.TimeoutExpired as exc:
        output = "".join(part if isinstance(part, str) else (part or b"").decode() for part in (exc.stdout, exc.stderr))
        code, status = None, "timeout"
    except OSError as exc:
        output, code, status = str(exc), None, "failed"
    log.write_text(output, encoding="utf-8")
    return {
        "status": status or ("passed" if code == 0 else "failed"),
        "exit_code": code,
        "duration_seconds": round(time.monotonic() - started, 2),
        "summary": compact(output, SUMMARY_LINES),
        "full_log": paths.relative(log),
    }


def recent_commits(paths: ProjectPaths, count: int = LOG_COMMITS) -> list[str]:
    """The last commits as ``<hash> <subject>`` lines, or none outside a Git repository."""
    try:
        process = subprocess.run(
            ["git", "log", f"-{count}", "--format=%h %s"],
            cwd=paths.root,
            text=True,
            capture_output=True,
            check=False,
        )
    except OSError:
        return []
    return process.stdout.splitlines() if process.returncode == 0 else []


def progress(paths: ProjectPaths) -> JSONDict:
    """How many tasks are in each status, and where the current run stands."""
    tasks = load_json(paths.tasks, {}).get("tasks") or []
    run = load_json(paths.run, {})
    return {
        "tasks": dict(sorted(Counter(str(task.get("status", "unknown")) for task in tasks).items())),
        "run_status": run.get("status"),
        "current_task": run.get("current_task"),
        "blocker": run.get("blocker"),
    }


def next_action(init: JSONDict, smoke: JSONDict) -> str:
    if init["status"] not in {"passed", "skipped"} or smoke["status"] not in {"passed", "skipped"}:
        return "fix-project"
    return "configure-smoke" if smoke["status"] == "skipped" else "continue"


def start(paths: ProjectPaths, *, skip_init: bool = False, timeout: float = INIT_TIMEOUT) -> tuple[JSONDict, int]:
    """Prepare and verify the project, record the session and return the report and its exit code."""
    init = {"status": "skipped", "reason": "--skip-init"} if skip_init else run_init(paths, timeout)
    smoke, _ = execute_profile(paths, "smoke", SUMMARY_LINES)
    action = next_action(init, smoke)
    report: JSONDict = {
        "status": "red" if action == "fix-project" else "green" if action == "continue" else "unverified",
        "started_at": now(),
        "init": init,
        "smoke": smoke,
        "progress": progress(paths),
        "recent_commits": recent_commits(paths),
        "next_action": action,
        "instruction": NEXT_ACTIONS[action],
        "learning_proposals": len(learnings.pending(paths)),
    }
    paths.state.mkdir(parents=True, exist_ok=True)
    write_json_atomic(paths.state / "session.json", report)
    return report, EXIT_RED if action == "fix-project" else EXIT_GREEN


def failing_lines(step: JSONDict) -> list[str]:
    """The compact output of a failed init or smoke step."""
    if "commands" in step:
        failed = [item for item in step["commands"] if item.get("exit_code") != 0]
        return [f"$ {failed[-1]['command']}", *failed[-1]["summary"]] if failed else []
    return list(step.get("summary") or [])


def context(report: JSONDict) -> str:
    """The report as short Markdown for the agent's context at the start of a session."""
    init, smoke, state = report["init"], report["smoke"], report["progress"]
    lines = [
        f"# Jotta session start: {report['status']}",
        "",
        f"- Init script: {init['status']}" + (f" ({init['full_log']})" if init.get("full_log") else ""),
        f"- Smoke profile: {smoke['status']}" + (f" ({smoke['receipt']})" if smoke.get("receipt") else ""),
        "- Tasks: " + (", ".join(f"{name} {count}" for name, count in state["tasks"].items()) or "none synced"),
        f"- Run: {state['run_status'] or 'idle'}"
        + (f", current task {state['current_task']}" if state.get("current_task") else ""),
    ]
    if state.get("blocker"):
        lines.append(f"- Blocker: {state['blocker']}")
    if report.get("learning_proposals"):
        lines.append(
            f"- Learning proposals: {report['learning_proposals']} waiting for the user's review (`jotta learn list`)"
        )
    for name, step in (("Init", init), ("Smoke", smoke)):
        if step["status"] in {"failed", "timeout"}:
            lines += ["", f"## {name} output", "", "```text", *failing_lines(step), "```"]
    if report["recent_commits"]:
        lines += ["", "## Recent commits", "", *[f"- {commit}" for commit in report["recent_commits"]]]
    lines += ["", f"**Next:** {report['instruction']}"]
    return "\n".join(lines) + "\n"


def run(paths: ProjectPaths, args: argparse.Namespace) -> int:
    """Dispatch ``jotta session start``."""
    report, code = start(paths, skip_init=args.skip_init, timeout=args.timeout)
    if args.format == "markdown":
        print(context(report), end="")
    else:
        print_json(report)
    return code
