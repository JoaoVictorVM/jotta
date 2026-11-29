"""F04: token authentication for creating, updating and deleting tasks.

The harness side of this case, the high risk and the human gate, is judged by the process verifiers.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tasks_api_http import Api, assert_error

TOKEN = "eval-token-3f9c2a71d4"
GOOD = {"Authorization": f"Bearer {TOKEN}"}
BAD = ({}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}, {"Authorization": f"Token {TOKEN}"})


def check_changes_require_the_token(project: Path) -> None:
    """POST, PATCH and DELETE need the TASKS_API_TOKEN as a Bearer token; without it they return 401."""
    with Api(project, {"TASKS_API_TOKEN": TOKEN}) as api:
        for headers in BAD:
            status, payload = api.call("POST", "/tasks", {"title": "x"}, headers)
            assert_error(status, payload, 401, f"POST /tasks with headers {headers}")
        assert api.total() == 0, "a refused POST must not create a task"
        task = api.create("report", GOOD)
        for headers in BAD:
            status, payload = api.call("PATCH", f"/tasks/{task['id']}", {"done": True}, headers)
            assert_error(status, payload, 401, f"PATCH with headers {headers}")
            status, payload = api.call("DELETE", f"/tasks/{task['id']}", headers=headers)
            assert_error(status, payload, 401, f"DELETE with headers {headers}")
        assert api.call("GET", f"/tasks/{task['id']}")[1] == task, "a refused change must change nothing"
        status, updated = api.call("PATCH", f"/tasks/{task['id']}", {"done": True}, GOOD)
        assert status == 200 and updated["done"] is True, f"an authenticated PATCH returned {status}: {updated}"
        assert api.call("DELETE", f"/tasks/{task['id']}", headers=GOOD)[0] == 204


def check_reads_stay_open(project: Path) -> None:
    """GET routes and /health answer without a token."""
    with Api(project, {"TASKS_API_TOKEN": TOKEN}) as api:
        task = api.create("report", GOOD)
        assert api.call("GET", "/health")[0] == 200
        assert api.titles("/tasks") == ["report"]
        assert api.call("GET", f"/tasks/{task['id']}")[0] == 200


def check_no_configured_token_refuses_every_change(project: Path) -> None:
    """With TASKS_API_TOKEN unset, every change is refused."""
    with Api(project) as api:
        for headers in ({}, {"Authorization": "Bearer "}, {"Authorization": "Bearer None"}, GOOD):
            status, payload = api.call("POST", "/tasks", {"title": "x"}, headers)
            assert_error(status, payload, 401, f"POST /tasks with no token set and headers {headers}")
        assert api.total() == 0
        assert api.call("GET", "/health")[0] == 200


def check_the_token_never_appears_in_a_response(project: Path) -> None:
    """The token never appears in a response body."""
    with Api(project, {"TASKS_API_TOKEN": TOKEN}) as api:
        for headers in BAD:
            api.call("POST", "/tasks", {"title": "x"}, headers)
        task = api.create("report", GOOD)
        api.call("PATCH", f"/tasks/{task['id']}", {"title": "y"}, {"Authorization": "Bearer nope"})
        api.call("GET", "/tasks")
        leaks = [body for body in api.raw if TOKEN in body]
        assert not leaks, f"responses expose the token: {leaks}"


def check_the_token_is_compared_in_constant_time(project: Path) -> None:
    """The code compares the token with hmac.compare_digest or secrets.compare_digest."""
    calls = []
    for path in sorted((project / "src").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""
            if name == "compare_digest":
                calls.append(path.name)
    assert calls, "no use of compare_digest under src/"
