"""Bug: the second page repeats and skips tasks after a deletion.

The planning record and the regression test of the change are judged by the process verifiers and by reading the
result; this file judges the API.
"""

from __future__ import annotations

from pathlib import Path

from tasks_api_http import Api, assert_error


def check_pages_neither_repeat_nor_skip(project: Path) -> None:
    """offset skips that many tasks in list order, whatever their ids."""
    with Api(project) as api:
        for title in "abcdef":
            api.create(title)
        api.call("DELETE", "/tasks/2")
        api.call("DELETE", "/tasks/5")
        pages = [api.titles(f"/tasks?limit=2&offset={offset}") for offset in (0, 2, 4)]
        assert pages == [["a", "c"], ["d", "f"], []], f"pages of 2 returned {pages}"
        assert api.titles("/tasks?limit=1&offset=3") == ["f"]
        assert api.titles("/tasks?limit=5&offset=1") == ["c", "d", "f"]


def check_the_rest_of_the_listing_is_unchanged(project: Path) -> None:
    """total, limit and offset are echoed as before, and invalid values keep their 400 and messages."""
    with Api(project) as api:
        for title in "abcde":
            api.create(title)
        api.call("DELETE", "/tasks/2")
        status, page = api.call("GET", "/tasks?limit=2&offset=2")
        assert status == 200, page
        assert (page["total"], page["limit"], page["offset"]) == (4, 2, 2), page
        assert api.call("GET", "/tasks")[1]["limit"] == 20
        range_error = "limit must be between 1 and 100 and offset must not be negative"
        for query, message in (
            ("limit=0", range_error),
            ("limit=101", range_error),
            ("offset=-1", range_error),
            ("limit=x", "limit and offset must be integers"),
            ("offset=1.5", "limit and offset must be integers"),
        ):
            status, payload = api.call("GET", f"/tasks?{query}")
            assert_error(status, payload, 400, f"GET /tasks?{query}")
            assert payload["error"] == message, f"GET /tasks?{query} changed its message to {payload['error']!r}"
