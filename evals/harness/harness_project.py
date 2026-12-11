"""A disposable project with Jotta installed, for the executable harness cases in this folder.

Each check of a harness case receives an empty folder. ``Project.create`` makes it a Git repository, installs Jotta
with every adapter, writes a PRD, synchronizes the tasks and commits the result. Every ``jotta`` call runs as a
separate process, as an agent or a hook would run it, with the agents' transcript folders pointed at empty folders
so no check reads the sessions of the machine running it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PRD = """# PRD

## Features

### F01: Login

Users sign in with a password.

### F02: Task list

Users see their tasks.

### F03: Home screen

Users see a summary of their tasks.

## Dependency Graph

| # | Feature | Priority | Dependencies |
|---|---|---|---|
| F01 | Login | 1 | None |
| F02 | Task list | 2 | F01 |
| F03 | Home screen | 3 | F02 |

## Execution Waves

- **Wave 1**: F01
- **Wave 2**: F02
- **Wave 3**: F03
"""
GIT_IDENTITY = ("-c", "user.name=Jotta Eval", "-c", "user.email=eval@jotta.invalid", "-c", "core.autocrlf=false")
PYTHON = f'"{sys.executable}"'
PASSING = f'{PYTHON} -c "print(1)"'
FAILING = f'{PYTHON} -c "import sys; sys.exit(1)"'


@dataclass(frozen=True)
class Result:
    code: int
    out: str
    err: str

    def json(self) -> Any:
        return json.loads(self.out)


class Project:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.extra_env: dict[str, str] = {}

    @classmethod
    def create(cls, folder: Path, prd: str = PRD, *, git: bool = True) -> Project:
        project = cls(folder / "project")
        project.root.mkdir(parents=True)
        (project.root / "src").mkdir()
        (project.root / "src" / "app.py").write_text("print('app')\n", encoding="utf-8")
        if git:
            project.git("init", "-q")
        project.expect(0, "install", "--target", str(project.root))
        project.write(".planning/PRD.md", prd)
        project.expect(0, "sync-tasks")
        if git:
            project.git("add", "-A")
            project.git("commit", "-qm", "chore: projeto inicial")
        return project

    def env(self) -> dict[str, str]:
        homes = self.root.parent / "agent-homes"
        base = {key: value for key, value in os.environ.items() if key != "ORCA_CLI_COMMAND"}
        return {
            **base,
            "CLAUDE_CONFIG_DIR": str(homes / "claude"),
            "CODEX_HOME": str(homes / "codex"),
            "JOTTA_HOME": str(homes / "jotta"),
            **self.extra_env,
        }

    def run(self, *args: str, stdin: str | None = None, root: bool = True) -> Result:
        """Run ``jotta`` with ``args``; ``root`` passes ``--root`` unless the command takes no project."""
        prefix = ["--root", str(self.root)] if root and args[0] != "install" else []
        result = subprocess.run(
            [sys.executable, "-m", "jotta", *prefix, *args],
            cwd=self.root,
            env=self.env(),
            input=stdin,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        return Result(result.returncode, result.stdout, result.stderr)

    def expect(self, code: int, *args: str, stdin: str | None = None) -> Result:
        """Run ``jotta`` and fail the check unless it exits with ``code``."""
        result = self.run(*args, stdin=stdin)
        assert result.code == code, (
            f"jotta {' '.join(args)} exited with {result.code}, not {code}: {result.out}{result.err}"
        )
        return result

    def hook(self, event: str, payload: dict[str, Any], agent: str = "claude") -> Result:
        """Send a hook event the way the agent would, from the project folder."""
        body = json.dumps({"cwd": str(self.root), **payload})
        return self.run("hook", event, "--agent", agent, stdin=body, root=False)

    def edit(self, path: str, tool: str = "Edit") -> Result:
        return self.hook("pre-tool-use", {"tool_name": tool, "tool_input": {"file_path": path}})

    def shell(self, command: str, agent: str = "claude") -> Result:
        return self.hook("pre-tool-use", {"tool_name": "Bash", "tool_input": {"command": command}}, agent)

    def stop(self) -> Result:
        return self.hook("stop", {"hook_event_name": "Stop", "stop_hook_active": False})

    def git(self, *args: str) -> str:
        result = subprocess.run(
            ["git", *GIT_IDENTITY, *args], cwd=self.root, capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, f"git {' '.join(args)} failed: {result.stderr.strip()}"
        return result.stdout

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def read(self, relative: str) -> str:
        return (self.root / relative).read_text(encoding="utf-8")

    def data(self, relative: str) -> Any:
        return json.loads(self.read(relative))

    def state(self, name: str) -> Any:
        return self.data(f".jotta/runtime/state/{name}")

    def task(self, task_id: str) -> dict[str, Any]:
        tasks = {task["id"]: task for task in self.state("tasks.json")["tasks"]}
        assert task_id in tasks, f"tasks.json has no {task_id}"
        return dict(tasks[task_id])

    def gates(self, **profiles: list[str]) -> None:
        """Replace quality profiles in ``gates.json``."""
        path = ".jotta/sensors/computational/gates.json"
        data = self.data(path)
        data["profiles"].update(profiles)
        self.write(path, json.dumps(data, indent=2))
