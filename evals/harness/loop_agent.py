"""A stand-in for the agent CLI, for the harness cases of ``jotta loop``.

``with_agent`` puts a fake ``claude`` command first on the PATH of a disposable project. The fake reads the prompt
from stdin, as the loop sends it, records the call and takes the next action of its plan. As an implementer it
records the task as completed with ``jotta checkpoint``, unless the plan says ``crash`` or ``block``. As the final
QA reviewer it writes an approving review to the path the prompt names, unless the plan says ``reject``. When the
prompt names a running app, the reviewer opens it and records a UI check that passes when the page shows the task
list.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from harness_project import PASSING, Project

GATE = "authentication-model-change: a person must approve the login model"
AGENT = """
import json, os, re, subprocess, sys
from pathlib import Path

prompt = sys.stdin.read()
found = re.search(r"Task: (\\S+)", prompt)
task = found.group(1) if found else "final-qa"
calls = Path(os.environ["FAKE_AGENT_CALLS"])
done = calls.read_text().splitlines() if calls.exists() else []
with calls.open("a") as log:
    log.write(json.dumps({"task": task, "argv": sys.argv[1:], "prompt": prompt}) + "\\n")
plan = json.loads(os.environ["FAKE_AGENT_PLAN"])
action = plan[len(done)] if len(done) < len(plan) else "complete"
jotta = [sys.executable, "-m", "jotta"]
if action == "crash":
    sys.exit(3)
if task == "final-qa":
    review = Path(re.search(r"Write your result as JSON to (\\S+) with", prompt).group(1))
    review.parent.mkdir(parents=True, exist_ok=True)
    checks = []
    app = re.search(r"The app is running at (\\S+), started", prompt)
    if app:
        import urllib.request
        html = urllib.request.urlopen(app.group(1), timeout=5).read().decode()
        shown = "Task list" in html
        checks.append({"criterion": "the home page shows the task list", "steps": ["open " + app.group(1)],
                       "result": "passed" if shown else "failed", "evidence": html[:80]})
    failed = action == "reject" or any(check["result"] != "passed" for check in checks)
    verdict = "changes-requested" if failed else "approved"
    review.write_text(json.dumps({"verdict": verdict, "blocking_findings": [], "ui_checks": checks}))
    sys.exit(0)
if action == "block":
    blocker = os.environ["FAKE_AGENT_GATE"]
    subprocess.run([*jotta, "checkpoint", "--status", "blocked", "--blocker", blocker], check=True)
    sys.exit(0)
subprocess.run([*jotta, "checkpoint", "--status", "completed", "--evidence", "fake agent"], check=True)
"""


def with_agent(folder: Path, plan: list[str], prd: str | None = None) -> Project:
    """A project with a passing ``smoke`` and ``full`` whose ``claude`` command is the fake agent."""
    project = Project.create(folder) if prd is None else Project.create(folder, prd)
    project.gates(smoke=[PASSING], full=[PASSING])
    bin_folder = folder / "bin"
    bin_folder.mkdir()
    script = folder / "agent.py"
    script.write_text(AGENT, encoding="utf-8")
    if os.name == "nt":
        (bin_folder / "claude.cmd").write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        launcher = bin_folder / "claude"
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        launcher.chmod(0o755)
    project.extra_env.update(
        {
            "PATH": str(bin_folder) + os.pathsep + os.environ.get("PATH", ""),
            "FAKE_AGENT_PLAN": json.dumps(plan),
            "FAKE_AGENT_CALLS": str(folder / "calls.jsonl"),
            "FAKE_AGENT_GATE": GATE,
        }
    )
    return project


def calls(folder: Path) -> list[dict[str, Any]]:
    """Every call the fake agent received, in order."""
    path = folder / "calls.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
