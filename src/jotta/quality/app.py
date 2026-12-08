"""Run the project's app for a checkout on a port of its own, so each worktree can be exercised and reviewed.

``app.start`` in ``config.yaml`` is the command that serves the app. ``{port}`` in it is replaced with the port the
app receives, which is also in the ``PORT`` environment variable. Each app has a name, usually the task or the
worktree, and gets the first free port of ``app.port_range`` that no other running app holds. The registry of the
running apps is ``.jotta/runtime/state/apps.json`` in the control root, and each app writes its output to
``.jotta/runtime/logs/app/<name>.log``, which ``jotta app logs`` returns in compact form.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from jotta.core.config import integer, section
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, load_json, now, write_json_atomic
from jotta.quality.runner import compact

DEFAULT_PORTS = (4100, 4199)
DEFAULT_READY_TIMEOUT = 60
DEFAULT_LOG_LINES = 40
BROWSERS = ("playwright", "chrome-devtools", "none")
DEFAULT_BROWSER = "playwright"
HOST = "127.0.0.1"
NAME = re.compile(r"[^A-Za-z0-9_-]+")


def settings(paths: ProjectPaths) -> JSONDict:
    """The ``app`` section of ``config.yaml`` with its defaults."""
    values = section(paths, "app")
    start = values.get("start", "")
    match = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*", values.get("port_range", ""))
    first, last = (int(match.group(1)), int(match.group(2))) if match else DEFAULT_PORTS
    browser = values.get("browser", DEFAULT_BROWSER)
    ready_path = values.get("ready_path", "/")
    return {
        "start": None if start.lower() in {"", "null", "none", "~"} else start,
        "ports": (min(first, last), max(first, last)),
        "ready_path": ready_path if ready_path.startswith("/") else f"/{ready_path}",
        "ready_timeout": integer(values, "ready_timeout_seconds", DEFAULT_READY_TIMEOUT) or DEFAULT_READY_TIMEOUT,
        "browser": browser if browser in BROWSERS else DEFAULT_BROWSER,
    }


def app_name(name: str | None, cwd: Path, root: Path) -> str:
    """The app's name: the one given, the checkout folder's name for another checkout, or ``main``."""
    if not name:
        name = "main" if cwd.resolve() == root.resolve() else cwd.resolve().name
    return NAME.sub("-", name).strip("-") or "main"


def registry_path(paths: ProjectPaths) -> Path:
    return paths.state / "apps.json"


def load_registry(paths: ProjectPaths) -> dict[str, JSONDict]:
    apps = load_json(registry_path(paths), {"apps": {}}).get("apps")
    return apps if isinstance(apps, dict) else {}


def save_registry(paths: ProjectPaths, apps: dict[str, JSONDict]) -> None:
    write_json_atomic(registry_path(paths), {"schema_version": 1, "apps": apps})


def log_path(paths: ProjectPaths, name: str) -> Path:
    return paths.runtime / "logs" / "app" / f"{name}.log"


def alive(pid: int | None) -> bool:
    """Whether the process ``pid`` is still running."""
    if not pid or pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        try:
            return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        # A child of this process that exited stays a zombie, which signal 0 still reaches, until it is reaped.
        if os.waitpid(pid, os.WNOHANG)[0] == pid:
            return False
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((HOST, port))
        except OSError:
            return False
    return True


def free_port(ports: tuple[int, int], taken: set[int]) -> int | None:
    """The first port of the range that no registered app holds and nothing else listens on."""
    for port in range(ports[0], ports[1] + 1):
        if port not in taken and port_free(port):
            return port
    return None


def responds(url: str) -> bool:
    """Whether something answers HTTP at ``url``; an error status still means the app is up."""
    try:
        with urllib.request.urlopen(url, timeout=2):  # noqa: S310 - a local URL the runtime built itself
            return True
    except urllib.error.HTTPError:
        return True
    except (urllib.error.URLError, OSError):
        return False


def terminate(pid: int) -> None:
    """Stop ``pid`` and the processes it started."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    deadline = time.monotonic() + 5
    while alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    if alive(pid):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pid, signal.SIGKILL)


def log_lines(path: Path, lines: int = DEFAULT_LOG_LINES) -> list[str]:
    """The compact view of an app log: its error lines, or else its last lines."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return compact(text, lines)


def spawn(command: str, cwd: Path, port: int, log: Path) -> subprocess.Popen[bytes]:
    """Start ``command`` detached from this process, with its output in ``log``."""
    log.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PORT": str(port)}
    windows = sys.platform == "win32"
    with log.open("wb") as output:
        return subprocess.Popen(  # noqa: S602 - the user's own start command from config.yaml
            command,
            cwd=cwd,
            env=env,
            shell=True,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if windows else 0,
            start_new_session=not windows,
        )


def describe(paths: ProjectPaths, name: str, entry: JSONDict) -> JSONDict:
    running = alive(entry.get("pid"))
    return {
        "name": name,
        "status": "running" if running else "stopped",
        "url": entry.get("url"),
        "port": entry.get("port"),
        "pid": entry.get("pid"),
        "cwd": entry.get("cwd"),
        "log": entry.get("log"),
        "responding": running and responds(str(entry.get("url"))),
        "started_at": entry.get("started_at"),
    }


def start(paths: ProjectPaths, name: str | None = None, cwd: Path | None = None) -> tuple[JSONDict, int]:
    """Start the app of ``cwd`` on a port of its own and wait until it answers HTTP.

    Returns the app with exit code 0, or the failure with 1, or 2 when ``app.start`` is not configured.
    """
    config = settings(paths)
    folder = (cwd or paths.root).resolve()
    app = app_name(name, folder, paths.root)
    if config["start"] is None:
        instruction = "Set app.start in .jotta/config.yaml to the command that serves the app, with {port}."
        return {"status": "not-configured", "name": app, "instruction": instruction}, 2
    if not folder.is_dir():
        return {"status": "invalid", "name": app, "error": f"{folder} is not a folder"}, 2
    apps = load_registry(paths)
    existing = apps.get(app)
    if existing and alive(existing.get("pid")):
        return {**describe(paths, app, existing), "reused": True}, 0
    taken = {int(entry["port"]) for other, entry in apps.items() if other != app and alive(entry.get("pid"))}
    port = free_port(config["ports"], taken)
    if port is None:
        first, last = config["ports"]
        return {"status": "failed", "name": app, "error": f"no free port in app.port_range {first}-{last}"}, 1
    command = str(config["start"]).replace("{port}", str(port))
    log = log_path(paths, app)
    url = f"http://{HOST}:{port}{config['ready_path']}"
    try:
        process = spawn(command, folder, port, log)
    except OSError as exc:
        return {"status": "failed", "name": app, "error": f"could not start {command}: {exc}"}, 1
    entry: JSONDict = {
        "pid": process.pid,
        "port": port,
        "url": f"http://{HOST}:{port}",
        "cwd": str(folder),
        "command": command,
        "log": paths.relative(log),
        "started_at": now(),
    }
    apps[app] = entry
    save_registry(paths, apps)
    deadline = time.monotonic() + float(config["ready_timeout"])
    while time.monotonic() < deadline:
        if process.poll() is not None:
            reason = f"the app exited with code {process.returncode} before it answered on port {port}"
            return failed(paths, app, process, reason, log)
        if responds(url):
            return {**describe(paths, app, entry), "responding": True}, 0
        time.sleep(0.25)
    return failed(paths, app, process, f"the app did not answer {url} within {config['ready_timeout']}s", log)


def failed(
    paths: ProjectPaths, name: str, process: subprocess.Popen[bytes], reason: str, log: Path
) -> tuple[JSONDict, int]:
    """Stop an app that did not come up and report why, with the compact log."""
    if process.poll() is None:
        terminate(process.pid)
    apps = load_registry(paths)
    apps.pop(name, None)
    save_registry(paths, apps)
    return {"status": "failed", "name": name, "error": reason, "log": paths.relative(log), "output": log_lines(log)}, 1


def stop(paths: ProjectPaths, names: list[str] | None = None) -> JSONDict:
    """Stop the named apps, or every registered app when ``names`` is ``None``."""
    apps = load_registry(paths)
    stopped, unknown = [], []
    for name in list(apps) if names is None else names:
        entry = apps.pop(name, None)
        if entry is None:
            unknown.append(name)
            continue
        if alive(entry.get("pid")):
            terminate(int(entry["pid"]))
        stopped.append(name)
    save_registry(paths, apps)
    return {"status": "stopped", "stopped": stopped, "unknown": unknown}


def status(paths: ProjectPaths) -> JSONDict:
    """Every registered app, with whether its process runs and whether it answers HTTP."""
    return {"apps": [describe(paths, name, entry) for name, entry in sorted(load_registry(paths).items())]}


def logs(paths: ProjectPaths, name: str, lines: int = DEFAULT_LOG_LINES) -> tuple[JSONDict, int]:
    """The compact log of the app ``name``: its error lines, or else its last lines, and the full log's path."""
    entry = load_registry(paths).get(name)
    log = log_path(paths, name)
    if entry is None and not log.exists():
        return {"status": "unknown", "name": name, "error": f"no app named {name} has run"}, 2
    running = entry is not None and alive(entry.get("pid"))
    result = {"name": name, "status": "running" if running else "stopped", "log": paths.relative(log)}
    return {**result, "output": log_lines(log, lines)}, 0


def browser_server(browser: str) -> JSONDict | None:
    """The MCP server that gives an agent a headless browser, or ``None`` for ``none``."""
    if browser == "playwright":
        return {"command": "npx", "args": ["-y", "@playwright/mcp@latest", "--headless", "--isolated"]}
    if browser == "chrome-devtools":
        return {"command": "npx", "args": ["-y", "chrome-devtools-mcp@latest", "--headless", "--isolated"]}
    return None


def browser_args(paths: ProjectPaths, agent: str, browser: str) -> list[str]:
    """The arguments that give ``agent`` the browser MCP server for one unattended run.

    Claude Code reads the server from a file passed with ``--mcp-config`` and needs its tools allowed; Codex takes
    the server as ``-c`` overrides of its configuration.
    """
    server = browser_server(browser)
    if server is None:
        return []
    if agent == "claude":
        config = paths.runtime / "mcp" / f"{browser}.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"mcpServers": {browser: server}}, indent=2) + "\n", encoding="utf-8")
        return ["--mcp-config", str(config), "--allowedTools", f"mcp__{browser}"]
    if agent == "codex":
        key = browser.replace("-", "_")
        args = ", ".join(f'"{arg}"' for arg in server["args"])
        return ["-c", f'mcp_servers.{key}.command="{server["command"]}"', "-c", f"mcp_servers.{key}.args=[{args}]"]
    return []
