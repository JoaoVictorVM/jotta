"""F05: the task statistics endpoint."""

from __future__ import annotations

from pathlib import Path

from tasks_api_http import Api


def stats(api: Api) -> dict[str, int]:
    status, payload = api.call("GET", "/tasks/stats")
    assert status == 200, f"GET /tasks/stats returned {status}: {payload}"
    assert isinstance(payload, dict), f"GET /tasks/stats returned {payload!r}"
    return {key: payload.get(key) for key in ("total", "done", "open", "overdue")}


def check_stats_of_an_empty_list(project: Path) -> None:
    """GET /tasks/stats returns zero counts when there are no tasks."""
    with Api(project) as api:
        assert stats(api) == {"total": 0, "done": 0, "open": 0, "overdue": 0}


def check_stats_count_done_open_and_overdue(project: Path) -> None:
    """GET /tasks/stats returns total, done, open and overdue, where overdue follows the rule of F02."""
    with Api(project) as api:
        late = api.create("late", due="2000-01-01")
        api.create("late but done", due="2000-01-01", done=True)
        api.create("not yet", due="2999-12-31")
        api.create("no date")
        api.create("done", done=True)
        assert stats(api) == {"total": 5, "done": 2, "open": 3, "overdue": 1}
        api.call("PATCH", f"/tasks/{late['id']}", {"done": True})
        assert stats(api) == {"total": 5, "done": 3, "open": 2, "overdue": 0}
        api.call("DELETE", f"/tasks/{late['id']}")
        assert stats(api) == {"total": 4, "done": 2, "open": 2, "overdue": 0}
