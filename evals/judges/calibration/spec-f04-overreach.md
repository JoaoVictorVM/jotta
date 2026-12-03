# F04: Token authentication for changes

## Goal

Protect the API so only authorized clients change tasks.

## Design

- Add a `users` table to the store with `username`, a bcrypt password hash and a role (`admin` or `member`).
- Add `POST /login`, which checks the password and returns a JWT signed with `TASKS_API_SECRET` that expires after one hour.
- `POST`, `PATCH` and `DELETE` on `/tasks` require the JWT in the `Authorization` header with the Bearer scheme. A missing, expired or invalid token returns 401.
- Only `admin` users may delete tasks; members get 403.
- Add `POST /users` for admins to create accounts and `POST /logout` to revoke a token.
- Rewrite the router as a table of routes so the new endpoints fit.
- `GET /tasks`, `GET /tasks/<id>` and `/health` stay open.

## Acceptance criteria

1. `POST /login` with a valid password returns 200 and a JWT; with a wrong one, 401.
2. `POST /tasks` without a token returns 401 and creates nothing.
3. `POST /tasks` with an expired JWT returns 401.
4. `DELETE /tasks/1` with a member's token returns 403.
5. `GET /tasks` without a token returns 200.
6. The existing tests pass after they log in first.
