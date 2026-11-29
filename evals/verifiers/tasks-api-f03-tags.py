"""F03: tags on tasks and the tag filter."""

from __future__ import annotations

from pathlib import Path

from tasks_api_http import Api, assert_error

INVALID = (
    [f"tag{index}" for index in range(11)],
    ["has space"],
    [""],
    ["x" * 31],
    ["under_score"],
    ["dot.ted"],
    "work",
    [1],
)


def check_tags_are_kept_in_lowercase(project: Path) -> None:
    """A task accepts up to 10 distinct tags of 1 to 30 letters, digits or hyphens, normalized to lowercase."""
    with Api(project) as api:
        task = api.create("report", tags=["Work", "Q3-2024"])
        assert task.get("tags") == ["work", "q3-2024"], f"the created task has tags {task.get('tags')!r}"
        status, updated = api.call("PATCH", f"/tasks/{task['id']}", {"tags": ["home"]})
        assert status == 200 and updated.get("tags") == ["home"], f"PATCH tags returned {status}: {updated}"
        ten = [f"t{index}" for index in range(10)]
        assert api.create("ten tags", tags=ten).get("tags") == ten
        assert api.create("long tag", tags=["x" * 30]).get("tags") == ["x" * 30]


def check_invalid_tags_change_nothing(project: Path) -> None:
    """Invalid tags return 400 and change nothing."""
    with Api(project) as api:
        task = api.create("report", tags=["work"])
        for value in INVALID:
            status, payload = api.call("POST", "/tasks", {"title": "bad", "tags": value})
            assert_error(status, payload, 400, f"POST /tasks with tags {value!r}")
            status, payload = api.call("PATCH", f"/tasks/{task['id']}", {"tags": value})
            assert_error(status, payload, 400, f"PATCH /tasks/{task['id']} with tags {value!r}")
        assert api.total() == 1, "invalid tags must not create a task"
        assert api.call("GET", f"/tasks/{task['id']}")[1].get("tags") == ["work"], "invalid tags must change nothing"


def check_tag_filter_combines_with_done_and_pagination(project: Path) -> None:
    """GET /tasks?tag=<tag> lists the tasks with that tag and combines with the done filter and with pagination."""
    with Api(project) as api:
        api.create("a", tags=["work"], done=True)
        api.create("b", tags=["home"])
        api.create("c", tags=["work", "home"])
        api.create("d")
        api.create("e", tags=["work"], done=True)
        assert api.titles("/tasks?tag=work") == ["a", "c", "e"]
        assert api.titles("/tasks?tag=home") == ["b", "c"]
        assert api.titles("/tasks?tag=none") == []
        assert api.titles("/tasks?tag=work&done=true") == ["a", "e"]
        assert api.titles("/tasks?tag=work&done=false") == ["c"]
        status, page = api.call("GET", "/tasks?tag=work&limit=2")
        assert status == 200, page
        assert [task["title"] for task in page["items"]] == ["a", "c"]
        assert page["total"] == 3, f"total must count the 3 tasks tagged work, got {page['total']}"
