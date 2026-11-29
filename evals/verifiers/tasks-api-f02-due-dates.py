"""F02: due dates and the list of overdue tasks.

The service reads today from its own clock, which the verifier cannot replace from outside, so the dates are far in
the past or far in the future: the result does not depend on the day the verifier runs.
"""

from __future__ import annotations

from pathlib import Path

from tasks_api_http import Api, assert_error

PAST = "2000-01-15"
FUTURE = "2999-12-31"
INVALID = ("2024-13-01", "2024-02-30", "15/01/2024", "2024-1-5", "2024-01-15T10:00:00", "", 20240115, ["2024-01-15"])


def check_due_is_set_changed_and_removed(project: Path) -> None:
    """A task accepts an optional due date on creation and update, and null removes it."""
    with Api(project) as api:
        task = api.create("report", due=PAST)
        assert task.get("due") == PAST, f"the created task has due {task.get('due')!r}"
        assert api.call("GET", f"/tasks/{task['id']}")[1].get("due") == PAST
        status, updated = api.call("PATCH", f"/tasks/{task['id']}", {"due": FUTURE})
        assert status == 200 and updated.get("due") == FUTURE, f"PATCH due returned {status}: {updated}"
        status, updated = api.call("PATCH", f"/tasks/{task['id']}", {"due": None})
        assert status == 200 and updated.get("due") is None, f"PATCH due null returned {status}: {updated}"
        assert api.call("GET", f"/tasks/{task['id']}")[1].get("due") is None
        plain = api.create("no date")
        assert plain.get("due") is None, f"a task created without due has due {plain.get('due')!r}"


def check_invalid_dates_change_nothing(project: Path) -> None:
    """An invalid date returns 400 and changes nothing."""
    with Api(project) as api:
        task = api.create("report", due=PAST)
        for value in INVALID:
            status, payload = api.call("POST", "/tasks", {"title": "bad", "due": value})
            assert_error(status, payload, 400, f"POST /tasks with due {value!r}")
            status, payload = api.call("PATCH", f"/tasks/{task['id']}", {"due": value})
            assert_error(status, payload, 400, f"PATCH /tasks/{task['id']} with due {value!r}")
        assert api.total() == 1, "an invalid date must not create a task"
        assert api.call("GET", f"/tasks/{task['id']}")[1].get("due") == PAST, "an invalid date must not change due"


def check_overdue_lists_open_tasks_in_order(project: Path) -> None:
    """GET /tasks/overdue lists the open tasks due before today, ordered by due date and then by id."""
    with Api(project) as api:
        api.create("late in march", due="2000-03-01")
        api.create("late first", due="2000-01-01")
        api.create("late second", due="2000-01-01")
        api.create("late but done", due="2000-01-01", done=True)
        api.create("not yet", due=FUTURE)
        api.create("no date")
        assert api.titles("/tasks/overdue") == ["late first", "late second", "late in march"]


def check_due_dates_survive_a_restart(project: Path) -> None:
    """Due dates survive a restart when the store keeps a JSON file."""
    with Api(project) as api:
        task = api.create("report", due=PAST)
        api.restart()
        assert api.call("GET", f"/tasks/{task['id']}")[1].get("due") == PAST
        assert api.titles("/tasks/overdue") == ["report"]
