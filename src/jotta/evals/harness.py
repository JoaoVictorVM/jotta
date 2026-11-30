"""Run the executable harness cases in ``evals/harness/``.

The behavior cases in ``.jotta/evals/cases/`` describe what the harness must do. Those whose outcome Jotta decides
on its own, through its commands, hooks and generated settings, also have an executable version here: a file
``<NNN>-<slug>.py`` whose ``check_`` functions each receive an empty folder, build a disposable project there and
raise ``AssertionError`` when the harness breaks the case. The markdown case names that file in its front matter
under ``executable``. The cases that depend on an agent's judgment stay as scripts a person follows.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from jotta.core.state import JSONDict
from jotta.evals.cases import CaseError
from jotta.evals.verify import behavior_checks, load_module, run_check

CASE_FILE = re.compile(r"^(\d{3})-[a-z0-9-]+\.py$")
EXECUTABLE = re.compile(r"^executable:\s*(\S+)\s*$", re.MULTILINE)


def harness_cases(folder: Path) -> list[Path]:
    """The executable cases of ``folder``, ordered by number."""
    return sorted(path for path in folder.glob("*.py") if CASE_FILE.match(path.name))


def select(folder: Path, numbers: list[str] | None) -> list[Path]:
    cases = harness_cases(folder)
    if not numbers:
        return cases
    by_number = {path.name[:3]: path for path in cases}
    unknown = [number for number in numbers if number.zfill(3) not in by_number]
    if unknown:
        raise CaseError(f"no executable harness case {', '.join(unknown)}")
    return [by_number[number.zfill(3)] for number in dict.fromkeys(numbers)]


def run_harness_case(path: Path) -> JSONDict:
    """Run every check of one case, each in a new empty folder, and return the results."""
    results = []
    for check in behavior_checks(load_module(path)):
        with tempfile.TemporaryDirectory(
            prefix=f"jotta-harness-{path.stem[:3]}-", ignore_cleanup_errors=True
        ) as folder:
            results.append(run_check(check, Path(folder)))
    return {"case": path.stem, "passed": all(item["passed"] for item in results), "checks": results}


def executable_links(cases: Path) -> dict[str, str]:
    """The markdown cases that name an executable version, mapped to the path they name."""
    links = {}
    for path in sorted(cases.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---\n"):
            continue
        match = EXECUTABLE.search(text.split("---", 2)[1])
        if match:
            links[path.name] = match.group(1)
    return links
