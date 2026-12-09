"""Optional MCP servers for the project's agents, written to ``.mcp.json``.

Three servers are offered, each for one need:

- ``docs``: Context7, the current documentation of the libraries the project uses;
- ``github``: GitHub's own server, for issues, pull requests and CI from the agent;
- ``browser``: a headless browser, Playwright or Chrome DevTools as ``app.browser`` says, to check a UI in the app.

``.mcp.json`` is read by Claude Code and other agents that use the same format. A server already in the file is
never changed, so a person's edits survive. No credential is written: the GitHub server reads the token from the
``GITHUB_PERSONAL_ACCESS_TOKEN`` environment variable when the agent starts.
"""

from __future__ import annotations

import json
from pathlib import Path

from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict
from jotta.install.installer import EXCLUDE_HEADER, git_exclude_path, missing_excludes, repository_prefix
from jotta.quality import app

SERVERS = ("docs", "github", "browser")
GITHUB_TOKEN = "GITHUB_PERSONAL_ACCESS_TOKEN"
PURPOSES = {
    "docs": "library documentation (Context7)",
    "github": "GitHub issues, pull requests and CI",
    "browser": "a headless browser to check the app's UI",
}


def config_path(paths: ProjectPaths) -> Path:
    return paths.root / ".mcp.json"


def server(paths: ProjectPaths, name: str) -> tuple[str, JSONDict]:
    """The key and the ``.mcp.json`` entry of the server ``name``."""
    if name == "docs":
        return "context7", {"type": "http", "url": "https://mcp.context7.com/mcp"}
    if name == "github":
        entry = {
            "type": "http",
            "url": "https://api.githubcopilot.com/mcp/",
            "headers": {"Authorization": f"Bearer ${{{GITHUB_TOKEN}}}"},
        }
        return "github", entry
    if name == "browser":
        browser = str(app.settings(paths)["browser"])
        browser = browser if browser != "none" else app.DEFAULT_BROWSER
        definition = app.browser_server(browser) or {}
        return browser, {"type": "stdio", **definition}
    raise ValueError(f"unknown MCP server {name}; choose from {', '.join(SERVERS)}")


def add_servers(paths: ProjectPaths, names: list[str], git_exclude: bool = True) -> JSONDict:
    """Add the servers ``names`` to ``.mcp.json``, keeping every server already there.

    Returns what was added and kept, or an error, without writing, when the existing file cannot be read.
    """
    path = config_path(paths)
    if not names:
        return {"status": "skipped", "added": [], "kept": []}
    existed = path.exists()
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if existed else {}
    except (OSError, ValueError) as exc:
        return {"status": "error", "error": f".mcp.json could not be read, so nothing was written: {exc}"}
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(data, dict) or (servers is not None and not isinstance(servers, dict)):
        return {"status": "error", "error": ".mcp.json has no mcpServers object, so nothing was written"}
    servers = dict(servers or {})
    added, kept = [], []
    for name in dict.fromkeys(names):
        key, entry = server(paths, name)
        if key in servers:
            kept.append(key)
            continue
        servers[key] = entry
        added.append(key)
    result: JSONDict = {"status": "configured", "path": ".mcp.json", "added": added, "kept": kept}
    if added:
        path.write_text(json.dumps({**data, "mcpServers": servers}, indent=2) + "\n", encoding="utf-8")
    if added and not existed and git_exclude:
        result["git_exclude"] = exclude(paths.root)
    if "github" in added:
        result["needs"] = [f"export {GITHUB_TOKEN} with a GitHub token before starting the agent"]
    if any(key in added for key in ("playwright", "chrome-devtools")):
        result.setdefault("needs", []).append("Node.js, since the browser server runs with npx")
    return result


def exclude(root: Path) -> str | None:
    """Keep a ``.mcp.json`` that Jotta created out of Git, like the rest of the harness files."""
    path = git_exclude_path(root)
    if path is None:
        return None
    prefix = repository_prefix(root.resolve())
    entry = f"/{prefix}/.mcp.json" if prefix else "/.mcp.json"
    missing = missing_excludes(path, [entry])
    if missing:
        path.parent.mkdir(parents=True, exist_ok=True)
        current = path.read_text(encoding="utf-8") if path.exists() else ""
        header = "" if EXCLUDE_HEADER in current else f"{EXCLUDE_HEADER}\n"
        separator = "" if not current or current.endswith("\n") else "\n"
        path.write_text(current + separator + header + "\n".join(missing) + "\n", encoding="utf-8")
    return entry


def configured(paths: ProjectPaths) -> JSONDict:
    """The servers in ``.mcp.json`` and which of the offered ones each is."""
    path = config_path(paths)
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError) as exc:
        return {"status": "error", "error": f".mcp.json could not be read: {exc}"}
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    present = sorted(servers) if isinstance(servers, dict) else []
    offered = {name: server(paths, name)[0] for name in SERVERS}
    return {
        "path": ".mcp.json",
        "servers": present,
        "offered": {name: {"key": key, "configured": key in present} for name, key in offered.items()},
    }
