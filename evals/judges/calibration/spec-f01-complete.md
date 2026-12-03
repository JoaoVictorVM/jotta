# F01: Filter by status

## Goal

`GET /tasks` accepts an optional `done` query parameter that filters the list by status.

## Design

- `App.handle` reads `done` from the query before pagination.
- `done=true` keeps tasks whose `done` is `true`; `done=false` keeps the open ones.
- Any other value, including an empty one, returns `400` with `{"error": "done must be true or false"}`.
- The filter runs before `limit` and `offset`, so `total` is the number of filtered tasks and pages walk the filtered list.
- Without `done`, the route behaves as today.

## Out of scope

Sorting, filtering by other fields and changes to the store.

## Acceptance criteria

1. With one open and one completed task, `GET /tasks?done=true` returns only the completed task and `total` is 1.
2. `GET /tasks?done=false` returns only the open task and `total` is 1.
3. `GET /tasks?done=yes` and `GET /tasks?done=` return 400 with an `error` field.
4. With three completed tasks, `GET /tasks?done=true&limit=1&offset=1` returns the second one and `total` is 3.
5. `GET /tasks` without `done` returns every task, and the existing tests pass.

## Tests

Add one test per criterion to `tests/test_api.py`.
