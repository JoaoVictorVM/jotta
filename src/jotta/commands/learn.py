"""The ``jotta learn`` command: list, scan, propose, approve and reject learning proposals.

``approve`` and ``reject`` are a person's decision: the ``PreToolUse`` guard refuses them when an agent runs them.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from jotta.core.paths import ProjectPaths
from jotta.core.state import print_json
from jotta.memory import learnings

EXIT_INVALID = 2


def run(paths: ProjectPaths, args: argparse.Namespace) -> int:
    """Dispatch ``jotta learn list|scan|propose|approve|reject``."""
    command = args.learn_command
    if command == "list" and args.global_:
        path = learnings.global_path()
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        print_json({"learnings": learnings.parse_entries(text), "path": str(path)})
        return 0
    if command == "list":
        proposals = learnings.load(paths)["proposals"]
        shown = proposals if args.all else [item for item in proposals if item.get("status") == "provisional"]
        print_json({"proposals": shown, "learnings": paths.relative(learnings.learnings_path(paths))})
        return 0
    if command == "scan":
        created = learnings.scan(paths, Path(args.transcript) if args.transcript else None)
        print_json({"status": "scanned", "created": created, "pending": len(learnings.pending(paths))})
        return 0
    if command == "propose":
        proposal = learnings.propose(paths, args.title, args.learning, args.scope, args.evidence)
        print_json({"status": "proposed", "proposal": proposal})
        return 0
    try:
        if command == "approve":
            proposal = learnings.approve(
                paths,
                args.id,
                title=args.title,
                learning=args.learning,
                scope=args.scope,
                applies_to=args.applies_to,
                global_=args.global_,
                tags=learnings.tag_list(args.tags),
            )
            print_json({"status": "confirmed", "proposal": proposal})
        else:
            proposal = learnings.reject(paths, args.id, args.reason)
            print_json({"status": "rejected", "proposal": proposal})
    except (KeyError, ValueError) as exc:
        print_json({"status": "invalid", "error": str(exc.args[0])})
        return EXIT_INVALID
    return 0
