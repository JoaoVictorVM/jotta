from __future__ import annotations

import json
import sys
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from jotta.cli import main
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, load_json
from jotta.quality import app

PYTHON = f'"{sys.executable}"'
SERVE = f"{PYTHON} -m http.server {{port}} --bind 127.0.0.1 --directory site"
CRASH = f"{PYTHON} -c \"import sys; print('Error: cannot bind the database'); sys.exit(4)\""
PAGE = "<html><body><h1>Task list</h1><ul><li>Buy milk</li></ul></body></html>\n"


def configure(project: Path, **values: str) -> None:
    config = project / ".jotta" / "config.yaml"
    text = config.read_text(encoding="utf-8")
    for key, value in values.items():
        default = {"start": "null", "browser": "playwright", "ready_timeout_seconds": "60"}[key]
        text = text.replace(f"  {key}: {default}\n", f"  {key}: {value}\n", 1)
    config.write_text(text, encoding="utf-8")


def site(folder: Path, page: str = PAGE) -> Path:
    (folder / "site").mkdir(parents=True, exist_ok=True)
    (folder / "site" / "index.html").write_text(page, encoding="utf-8")
    return folder


def jotta(project: Path, capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, JSONDict]:
    code = main(["--root", str(project), *args])
    out = capsys.readouterr().out
    return code, json.loads(out[out.index("{") :]) if "{" in out else {}


@pytest.fixture
def served(project: Path) -> Iterator[Path]:
    """The template project with a static site and app.start serving it; every app is stopped afterwards."""
    configure(project, start=SERVE, ready_timeout_seconds="30")
    site(project)
    yield project
    app.stop(ProjectPaths(project))


def page(url: str) -> str:
    with urllib.request.urlopen(url, timeout=5) as response:  # noqa: S310 - a local test server
        return str(response.read().decode("utf-8"))


def test_each_checkout_gets_its_own_port(served: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, main_app = jotta(served, capsys, "app", "start")
    assert (code, main_app["name"], main_app["status"], main_app["responding"]) == (0, "main", "running", True)
    assert main_app["url"] == f"http://127.0.0.1:{main_app['port']}"
    assert 4100 <= main_app["port"] <= 4199
    assert "Task list" in page(main_app["url"])

    worktree = site(tmp_path / "wt-f01", PAGE.replace("Task list", "Task list F01"))
    code, other = jotta(served, capsys, "app", "start", "--cwd", str(worktree))
    assert (code, other["name"]) == (0, "wt-f01")
    assert other["port"] != main_app["port"]
    assert "Task list F01" in page(other["url"])

    code, again = jotta(served, capsys, "app", "start")
    assert (code, again["port"], again["reused"]) == (0, main_app["port"], True)
    registry = load_json(ProjectPaths(served).state / "apps.json", {})["apps"]
    assert set(registry) == {"main", "wt-f01"}

    listed = jotta(served, capsys, "app", "status")[1]["apps"]
    assert [(item["name"], item["status"], item["responding"]) for item in listed] == [
        ("main", "running", True),
        ("wt-f01", "running", True),
    ]

    code, logs = jotta(served, capsys, "app", "logs", "main")
    assert (code, logs["status"], logs["log"]) == (0, "running", ".jotta/runtime/logs/app/main.log")
    assert any("GET / " in line for line in logs["output"]), logs

    assert jotta(served, capsys, "app", "stop", "wt-f01")[1]["stopped"] == ["wt-f01"]
    assert not app.alive(other["pid"])
    result = jotta(served, capsys, "app", "stop", "--all")[1]
    assert (result["stopped"], result["unknown"]) == (["main"], [])
    assert jotta(served, capsys, "app", "status")[1]["apps"] == []
    assert jotta(served, capsys, "app", "logs", "main")[1]["status"] == "stopped"


def test_an_app_that_does_not_come_up_reports_its_log(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, result = jotta(project, capsys, "app", "start")
    assert (code, result["status"]) == (2, "not-configured")
    assert "app.start" in result["instruction"]

    configure(project, start=CRASH)
    code, result = jotta(project, capsys, "app", "start", "--name", "F01")
    assert (code, result["status"], result["name"]) == (1, "failed", "F01")
    assert "exited with code 4" in result["error"]
    assert result["output"] == ["Error: cannot bind the database"]
    assert app.load_registry(ProjectPaths(project)) == {}
    assert jotta(project, capsys, "app", "logs", "F99")[0] == 2


def test_settings_and_ports(project: Path) -> None:
    paths = ProjectPaths(project)
    config = app.settings(paths)
    assert (config["start"], config["ports"], config["ready_path"], config["browser"]) == (
        None,
        (4100, 4199),
        "/",
        "playwright",
    )
    text = (project / ".jotta" / "config.yaml").read_text(encoding="utf-8")
    text = text.replace("4100-4199", "5200-5100").replace("ready_path: /", "ready_path: health")
    (project / ".jotta" / "config.yaml").write_text(text.replace("browser: playwright", "browser: lynx"), "utf-8")
    config = app.settings(paths)
    assert (config["ports"], config["ready_path"], config["browser"]) == ((5100, 5200), "/health", "playwright")
    assert app.app_name(None, project, project) == "main"
    assert app.app_name("F01 login", project, project) == "F01-login"
    assert app.free_port((4100, 4101), {4100}) in {4101, None}


def test_browser_arguments_per_agent(project: Path) -> None:
    paths = ProjectPaths(project)
    claude = app.browser_args(paths, "claude", "playwright")
    assert claude[0] == "--mcp-config" and claude[2:] == ["--allowedTools", "mcp__playwright"]
    server = json.loads(Path(claude[1]).read_text(encoding="utf-8"))["mcpServers"]["playwright"]
    assert server["args"][:2] == ["-y", "@playwright/mcp@latest"] and "--headless" in server["args"]
    codex = app.browser_args(paths, "codex", "chrome-devtools")
    assert codex[:2] == ["-c", 'mcp_servers.chrome_devtools.command="npx"']
    assert codex[3].startswith('mcp_servers.chrome_devtools.args=["-y", "chrome-devtools-mcp@latest"')
    assert app.browser_args(paths, "claude", "none") == []
