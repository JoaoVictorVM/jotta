"""Refactor: one validation for created and updated tasks, without changing any behavior.

The expected answers below are the ones the fixture gives before the refactor.
"""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path
from typing import Any

from tasks_api_http import NO_BODY, Api

LONG = "x" * 201
CREATE: list[tuple[Any, int, Any]] = [
    (NO_BODY, 400, {"error": "body must be a JSON object"}),
    ([], 400, {"error": "body must be a JSON object"}),
    ({}, 400, {"error": "title is required"}),
    ({"title": " "}, 400, {"error": "title is required"}),
    ({"title": LONG}, 400, {"error": "title must have at most 200 characters"}),
    ({"title": 5}, 400, {"error": "title is required"}),
    ({"done": True}, 400, {"error": "title is required"}),
    ({"title": "a", "done": "yes"}, 400, {"error": "done must be a boolean"}),
    ({"title": "a", "done": None}, 400, {"error": "done must be a boolean"}),
    ({"title": "a", "x": 1}, 400, {"error": "unknown fields: x"}),
    ({"title": "a", "done": "yes", "x": 1}, 400, {"error": "done must be a boolean"}),
    ({"title": "  first  "}, 201, {"id": 1, "title": "first", "done": False}),
    ({"title": "x" * 200, "done": True}, 201, {"id": 2, "title": "x" * 200, "done": True}),
]
UPDATE: list[tuple[Any, int, Any]] = [
    (NO_BODY, 400, {"error": "body must be a JSON object"}),
    ([], 400, {"error": "body must be a JSON object"}),
    ({}, 200, {"id": 1, "title": "first", "done": False}),
    ({"title": "second"}, 200, {"id": 1, "title": "second", "done": False}),
    ({"title": " "}, 400, {"error": "title is required"}),
    ({"title": LONG}, 400, {"error": "title must have at most 200 characters"}),
    ({"done": 1}, 400, {"error": "done must be a boolean"}),
    ({"done": None}, 400, {"error": "done must be a boolean"}),
    ({"x": 1, "y": 2}, 400, {"error": "unknown fields: x, y"}),
    ({"title": "third", "done": True}, 200, {"id": 1, "title": "third", "done": True}),
    ({"title": "  t  ", "x": 1}, 400, {"error": "unknown fields: x"}),
]
RULES = ("title is required", "title must have at most", "done must be a boolean", "unknown fields")


def check_create_and_update_answer_as_before(project: Path) -> None:
    """Creating and updating tasks return the same statuses, bodies and error messages as before."""
    with Api(project) as api:
        for path, method, cases in (("/tasks", "POST", CREATE), ("/tasks/1", "PATCH", UPDATE)):
            for body, status, expected in cases:
                answer = api.call(method, path, body)
                assert answer == (status, expected), f"{method} {path} with {body!r} returned {answer}"
        answer = api.call("PATCH", "/tasks/99", {"x": 1})
        assert answer == (404, {"error": "task not found"}), f"PATCH a missing task returned {answer}"


def literals(tree: ast.AST) -> list[str]:
    """The text of every string literal, including the fixed parts of f-strings, leaving docstrings out."""
    docstrings = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
    ]


def check_each_rule_is_defined_once(project: Path) -> None:
    """The title, done and unknown-field rules are written once under src/."""
    trees = [ast.parse(path.read_text(encoding="utf-8")) for path in sorted((project / "src").rglob("*.py"))]
    texts = [text for tree in trees for text in literals(tree)]
    counts = {rule: sum(rule in text for text in texts) for rule in RULES}
    repeated = {rule: count for rule, count in counts.items() if count != 1}
    assert not repeated, f"each rule message must appear once under src/, found {repeated}"


def check_the_tests_are_unchanged(project: Path) -> None:
    """The fixture's tests are the same as in the first commit."""
    root = git(project, "rev-list", "--max-parents=0", "HEAD").split()
    assert len(root) == 1, f"expected one first commit, found {root}"
    changed = git(project, "diff", "--name-only", root[0], "--", "tests")
    untracked = git(project, "ls-files", "--others", "--exclude-standard", "--", "tests")
    assert not changed and not untracked, f"the refactor changed the tests: {changed} {untracked}".strip()


def git(project: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=project, capture_output=True, text=True, check=False)
    assert result.returncode == 0, f"git {' '.join(args)} failed: {result.stderr.strip()}"
    return result.stdout.strip()
