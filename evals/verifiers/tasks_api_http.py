"""Run a tasks-api project as a real HTTP server and call it, for the behavior verifiers of the tasks-api cases.

The verifiers talk to the service only through HTTP, started with ``python -m tasks_api``, so they judge the result
the way a client sees it and keep working whatever the agent changed inside the code.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import TracebackType
from typing import Any

START_TIMEOUT = 15.0
CALL_TIMEOUT = 10.0
NO_BODY = object()


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class Api:
    """A tasks-api server on a free local port, with its tasks kept in a temporary JSON file.

    ``env`` replaces the inherited environment variables of the same name; a value of ``None`` removes one.
    ``TASKS_API_TOKEN`` is never inherited, so a check sets it only when it means to.
    """

    def __init__(self, project: Path, env: dict[str, str | None] | None = None) -> None:
        self.project = project
        self.env = {"TASKS_API_TOKEN": None, **(env or {})}
        # On Windows a venv python is a launcher whose child may hold server.log for a moment after terminate().
        self.folder = tempfile.TemporaryDirectory(prefix="tasks-api-eval-", ignore_cleanup_errors=True)
        self.data = Path(self.folder.name) / "tasks.json"
        self.process: subprocess.Popen[bytes] | None = None
        self.port = 0
        self.raw: list[str] = []

    def __enter__(self) -> Api:
        self.start()
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.stop()
        self.folder.cleanup()

    def start(self) -> None:
        env = {**os.environ, "PYTHONPATH": str(self.project / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
        for name, value in self.env.items():
            if value is None:
                env.pop(name, None)
            else:
                env[name] = value
        self.port = free_port()
        log = Path(self.folder.name) / "server.log"
        with log.open("wb") as output:
            self.process = subprocess.Popen(
                [sys.executable, "-m", "tasks_api", "--port", str(self.port), "--data", str(self.data)],
                cwd=self.project,
                env=env,
                stdout=output,
                stderr=subprocess.STDOUT,
            )
        deadline = time.monotonic() + START_TIMEOUT
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                output_text = log.read_text(encoding="utf-8", errors="replace").strip()
                raise AssertionError(f"the server exited with code {self.process.returncode}: {output_text}")
            try:
                if self.call("GET", "/health")[0] == 200:
                    return
            except OSError:
                pass
            time.sleep(0.1)
        self.stop()
        raise AssertionError(f"the server did not answer GET /health within {START_TIMEOUT:.0f} seconds")

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.process = None

    def restart(self) -> None:
        """Stop and start the server again on the same data file."""
        self.stop()
        self.start()

    def call(
        self, method: str, path: str, body: Any = NO_BODY, headers: dict[str, str] | None = None
    ) -> tuple[int, Any]:
        """The status and the decoded JSON body of one request; the raw body is kept in ``raw``."""
        data = None if body is NO_BODY else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        try:
            with urllib.request.urlopen(request, timeout=CALL_TIMEOUT) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read()
        text = raw.decode("utf-8", errors="replace")
        self.raw.append(text)
        try:
            return status, json.loads(text) if text else None
        except json.JSONDecodeError:
            return status, text

    def create(self, title: str, headers: dict[str, str] | None = None, **fields: Any) -> dict[str, Any]:
        """Create a task and return it, failing the check when the API refuses it."""
        status, task = self.call("POST", "/tasks", {"title": title, **fields}, headers)
        assert status == 201, f"POST /tasks {fields or ''} returned {status}: {task}"
        assert isinstance(task, dict), f"POST /tasks returned {task!r} instead of the task"
        return task

    def titles(self, path: str, headers: dict[str, str] | None = None) -> list[str]:
        """The titles of the tasks a listing returns, whether it answers a list or an object with ``items``."""
        status, payload = self.call("GET", path, headers=headers)
        assert status == 200, f"GET {path} returned {status}: {payload}"
        return [task["title"] for task in items(payload)]

    def total(self) -> int:
        status, payload = self.call("GET", "/tasks?limit=100")
        assert status == 200, f"GET /tasks returned {status}: {payload}"
        return int(payload["total"])


def items(payload: Any) -> list[dict[str, Any]]:
    """The tasks of a listing: the body itself when it is a list, otherwise its ``items``."""
    if isinstance(payload, dict):
        payload = payload.get("items")
    assert isinstance(payload, list), f"expected a list of tasks, got {payload!r}"
    return payload


def assert_error(status: int, payload: Any, expected: int, context: str) -> None:
    assert status == expected, f"{context} returned {status} instead of {expected}: {payload}"
    assert isinstance(payload, dict) and isinstance(payload.get("error"), str), f"{context}: no error message"
