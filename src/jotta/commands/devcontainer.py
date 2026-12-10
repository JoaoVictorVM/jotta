"""The ``jotta devcontainer`` command: write the reference container for autonomous runs and check it."""

from __future__ import annotations

import argparse

from jotta.core.paths import ProjectPaths
from jotta.core.state import print_json
from jotta.isolation import devcontainer


def run(paths: ProjectPaths, args: argparse.Namespace) -> int:
    """Dispatch ``jotta devcontainer init|check``."""
    if args.devcontainer_command == "init":
        result, code = devcontainer.init(paths, args.network, args.force)
        print_json(result)
        return code
    result = devcontainer.check_project(paths)
    result["inside"] = devcontainer.inside()
    print_json(result)
    return 0 if result["status"] == "ok" else 1
