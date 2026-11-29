"""F01: filter the task list by status."""

from __future__ import annotations

from pathlib import Path

from tasks_api_http import Api, assert_error


def seed(api: Api) -> None:
    for title, done in (("a", True), ("b", False), ("c", True), ("d", False), ("e", True)):
        api.create(title, done=done)


def check_done_filters_the_list(project: Path) -> None:
    """GET /tasks?done=true lists only completed tasks and done=false only open ones."""
    with Api(project) as api:
        seed(api)
        assert api.titles("/tasks?done=true") == ["a", "c", "e"]
        assert api.titles("/tasks?done=false") == ["b", "d"]
        assert api.titles("/tasks") == ["a", "b", "c", "d", "e"], "without done the list must keep every task"


def check_other_values_are_rejected(project: Path) -> None:
    """Any other value of done returns 400 with an error message."""
    with Api(project) as api:
        seed(api)
        for value in ("yes", "1", "True", "none"):
            status, payload = api.call("GET", f"/tasks?done={value}")
            assert_error(status, payload, 400, f"GET /tasks?done={value}")


def check_filter_combines_with_pagination(project: Path) -> None:
    """The filter combines with limit and offset, and total counts the filtered tasks."""
    with Api(project) as api:
        seed(api)
        status, page = api.call("GET", "/tasks?done=true&limit=1")
        assert status == 200, page
        assert [task["title"] for task in page["items"]] == ["a"]
        assert page["total"] == 3, f"total must count the 3 completed tasks, got {page['total']}"
        # The completed tasks have ids 1, 3 and 5, so this offset gives c whether or not the planted offset bug
        # of the fixture was fixed: this case judges the filter, not that bug.
        status, page = api.call("GET", "/tasks?done=true&limit=1&offset=1")
        assert status == 200, page
        assert [task["title"] for task in page["items"]] == ["c"]
        assert api.call("GET", "/tasks?done=false")[1]["total"] == 2
