# F01: Filter by status

## Goal

Users want to see only some tasks, so the task list gets a status filter.

## Design

Add a `done` parameter to `GET /tasks` and filter the tasks with it. Keep the code clean and reuse the existing helpers.

## Acceptance criteria

- The filter works correctly.
- Errors are handled properly.
- Performance stays good.
- The code is well tested.
