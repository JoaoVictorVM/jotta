"""The ``jotta app`` command: start, inspect and stop the app of a checkout on a port of its own."""

from __future__ import annotations

import argparse
from pathlib import Path

from jotta.core.paths import ProjectPaths
from jotta.core.state import print_json
from jotta.quality import app


def run(paths: ProjectPaths, args: argparse.Namespace) -> int:
    """Dispatch ``jotta app start|status|logs|stop``."""
    if args.app_command == "start":
        cwd = Path(args.cwd) if args.cwd else None
        result, code = app.start(paths, args.name, cwd)
        print_json(result)
        return code
    if args.app_command == "logs":
        result, code = app.logs(paths, args.name, args.lines)
        print_json(result)
        return code
    if args.app_command == "stop":
        print_json(app.stop(paths, None if args.all or not args.name else [args.name]))
        return 0
    print_json(app.status(paths))
    return 0
