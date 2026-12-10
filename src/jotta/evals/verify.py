"""Run the verifiers of an eval case against a project folder.

Verifiers live next to the cases, in ``evals/verifiers/``:

- ``<case-id>.py`` holds the behavior checks of one case: every function whose name starts with ``check_`` takes
  the project folder and raises ``AssertionError`` when the result misses the expected behavior. Its docstring is
  the description shown in the result.
- ``process.py`` holds the process checks shared by every case; its ``checks_for(case)`` lists those that apply,
  and each takes the project folder and the case.

A check passes when it returns. Any exception fails it, with the message as the detail, so a crash in the project
under test is a failure and never stops the other checks.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

from jotta.core.state import JSONDict
from jotta.evals.cases import CaseError, load_cases

PROCESS = "process.py"


def load_module(path: Path) -> ModuleType:
    """Import a verifier file by its path, with its folder importable for shared helpers."""
    if not path.is_file():
        raise CaseError(f"no verifier {path.name} in {path.parent}")
    name = "jotta_eval_" + "".join(char if char.isalnum() else "_" for char in path.stem)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise CaseError(f"cannot load the verifier {path}")
    module = importlib.util.module_from_spec(spec)
    folder = str(path.parent)
    added = folder not in sys.path
    if added:
        sys.path.insert(0, folder)
    try:
        spec.loader.exec_module(module)
    finally:
        if added:
            sys.path.remove(folder)
    return module


def behavior_checks(module: ModuleType) -> list[Callable[..., Any]]:
    """The ``check_`` functions a verifier defines, in the order it defines them."""
    checks = [
        value
        for name, value in vars(module).items()
        if name.startswith("check_") and callable(value) and getattr(value, "__module__", None) == module.__name__
    ]
    if not checks:
        raise CaseError(f"the verifier {module.__name__} defines no check_ function")
    return checks


def run_check(check: Callable[..., Any], *args: Any) -> JSONDict:
    """The result of one check: its name, its description, whether it passed and why it failed."""
    description = " ".join((check.__doc__ or "").split())
    try:
        check(*args)
    except Exception as exc:  # noqa: BLE001 - a failing project may raise anything; it fails only this check.
        detail = str(exc) if isinstance(exc, AssertionError) else f"{type(exc).__name__}: {exc}"
        return {"name": check.__name__, "description": description, "passed": False, "detail": detail or "failed"}
    return {"name": check.__name__, "description": description, "passed": True, "detail": None}


def verify_case(
    case: JSONDict,
    project: Path,
    verifiers: Path,
    *,
    behavior: bool = True,
    process: bool = True,
    destination: str = "github",
) -> JSONDict:
    """Run the behavior checks, the process checks or both of ``case`` against ``project``.

    ``destination`` is where the run delivered its work: a ``github`` run must commit, a ``local`` one must not.
    """
    result: JSONDict = {"case": case["id"], "project": str(project)}
    if behavior:
        module = load_module(verifiers / f"{case['id']}.py")
        result["behavior"] = [run_check(check, project) for check in behavior_checks(module)]
    if process:
        checks = load_module(verifiers / PROCESS).checks_for(case, destination)
        result["process"] = [run_check(check, project, case) for check in checks]
    results = [*result.get("behavior", []), *result.get("process", [])]
    result["passed"] = bool(results) and all(item["passed"] for item in results)
    return result


def reference_patches(case: JSONDict, cases: list[JSONDict], references: Path) -> list[Path]:
    """The reference patches that solve ``case``: those of its dependencies first, then its own."""
    by_id = {item["id"]: item for item in cases}
    order: list[str] = []

    def visit(case_id: str) -> None:
        for dependency in by_id[case_id]["depends_on"]:
            visit(dependency)
        if case_id not in order:
            order.append(case_id)

    visit(case["id"])
    patches = [references / f"{case_id}.patch" for case_id in order]
    missing = [path.name for path in patches if not path.is_file()]
    if missing:
        raise CaseError(f"missing reference patches: {', '.join(missing)}")
    return patches


def plant_patch(case: JSONDict, plants: Path) -> Path | None:
    """The patch that plants content in the fixture before ``case`` runs, or ``None`` when the case plants nothing."""
    if "plant" not in case:
        return None
    path = plants / f"{case['plant']}.patch"
    if not path.is_file():
        raise CaseError(f"missing plant patch: {path.name}")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jotta.evals.verify", description=__doc__.splitlines()[0])
    parser.add_argument("case", help="the case id, such as tasks-api-f01-status-filter")
    parser.add_argument("project", type=Path, help="the project folder the task ran in")
    parser.add_argument("--evals", type=Path, default=Path("evals"), help="the evals folder (default: ./evals)")
    parser.add_argument(
        "--destination",
        choices=["github", "local"],
        default="github",
        help="where the run delivered its work: github must commit, local must not (default: github)",
    )
    only = parser.add_mutually_exclusive_group()
    only.add_argument("--behavior-only", action="store_true", help="skip the process checks")
    only.add_argument("--process-only", action="store_true", help="skip the behavior checks")
    args = parser.parse_args(argv)
    try:
        cases = {case["id"]: case for case in load_cases(args.evals / "cases")}
        if args.case not in cases:
            raise CaseError(f"unknown case {args.case}")
        result = verify_case(
            cases[args.case],
            args.project.resolve(),
            args.evals / "verifiers",
            behavior=not args.process_only,
            process=not args.behavior_only,
            destination=args.destination,
        )
    except CaseError as exc:
        print(json.dumps({"status": "invalid", "error": str(exc)}))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
