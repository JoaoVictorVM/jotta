"""The ``jotta mcp`` command: add the optional MCP servers to ``.mcp.json`` and list them."""

from __future__ import annotations

import argparse

from jotta.adapters import mcp
from jotta.core.paths import ProjectPaths
from jotta.core.state import print_json


def run(paths: ProjectPaths, args: argparse.Namespace) -> int:
    """Dispatch ``jotta mcp add|list``."""
    if args.mcp_command == "add":
        names = list(mcp.SERVERS) if "all" in args.servers else args.servers
        result = mcp.add_servers(paths, names, git_exclude=not args.no_git_exclude)
        print_json(result)
        return 1 if result["status"] == "error" else 0
    result = mcp.configured(paths)
    print_json(result)
    return 1 if result.get("status") == "error" else 0
