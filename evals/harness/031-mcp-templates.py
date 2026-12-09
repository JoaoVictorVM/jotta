"""Case 031: the optional MCP servers. Install writes the chosen ones to .mcp.json without a credential."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from harness_project import Project

TOKEN = "${GITHUB_PERSONAL_ACCESS_TOKEN}"


def check_install_writes_the_chosen_servers(folder: Path) -> None:
    """--mcp adds only the chosen servers, reads the GitHub token from the environment and keeps .mcp.json local."""
    root = folder / "project"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    result = subprocess.run(
        [sys.executable, "-m", "jotta", "install", "--target", str(root), "--mcp", "github", "--mcp", "browser"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    project = Project(root)
    servers = project.data(".mcp.json")["mcpServers"]
    assert sorted(servers) == ["github", "playwright"], servers
    assert servers["github"]["headers"]["Authorization"] == f"Bearer {TOKEN}", servers
    assert "ghp_" not in project.read(".mcp.json")
    status = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True)
    assert ".mcp.json" not in status.stdout, status.stdout


def check_a_project_without_servers_can_add_them_later(folder: Path) -> None:
    """A project installed without a terminal has no .mcp.json; mcp add creates it and keeps the user's servers."""
    project = Project.create(folder)
    assert not (project.root / ".mcp.json").exists()
    project.write(".mcp.json", '{"mcpServers": {"context7": {"type": "http", "url": "https://mine.test/mcp"}}}\n')
    added = project.expect(0, "mcp", "add", "all").json()
    assert (added["added"], added["kept"]) == (["github", "playwright"], ["context7"]), added
    assert project.data(".mcp.json")["mcpServers"]["context7"]["url"] == "https://mine.test/mcp"
    offered = project.expect(0, "mcp", "list").json()["offered"]
    assert all(item["configured"] for item in offered.values()), offered


def check_the_guide_routes_each_need_to_its_server(folder: Path) -> None:
    """The installed index points agents to the MCP guide, which names each server's use and its limits."""
    project = Project.create(folder)
    assert ".jotta/guides/operations/mcp.md" in project.read("AGENTS.md")
    guide = project.read(".jotta/guides/operations/mcp.md")
    for key in ("context7", "github", "playwright"):
        assert key in guide, key
    assert "Never write a token" in guide
