"""The ``jotta research check`` command: is the research file of a feature ready for its spec?"""

from __future__ import annotations

import argparse
import json

from jotta.core import research as research_phase
from jotta.core.paths import ProjectPaths
from jotta.core.prd import feature_for
from jotta.core.state import print_json

EXIT_INVALID = 2
READY = {"present", "not-needed", "off"}


def run(paths: ProjectPaths, args: argparse.Namespace) -> int:
    """Check the research of ``args.task``: exit 0 when the spec may start, 1 when it is missing or invalid."""
    feature = feature_for(paths.prd, args.task)
    if feature is None:
        print(json.dumps({"status": "invalid", "error": f"unknown feature {args.task}"}))
        return EXIT_INVALID
    result = research_phase.check(paths, feature)
    print_json({"task": feature["id"], **result})
    return 0 if result["status"] in READY else 1
