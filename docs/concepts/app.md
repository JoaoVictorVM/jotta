# App and browser QA

Unit tests do not show whether a page renders or a button works. `jotta app` runs the project's app so an agent, or the final QA reviewer, can exercise it, and keeps each checkout's app on its own port so parallel worktrees never collide.

## Configuration

The `app` section of `.jotta/config.yaml`:

```yaml
app:
  start: npm run dev -- --port {port}
  port_range: 4100-4199
  ready_path: /
  ready_timeout_seconds: 60
  browser: playwright
```

| Key | Meaning |
|---|---|
| `start` | The command that serves the app. `{port}` is replaced with the port it receives, which is also in the `PORT` environment variable. `null`, the default, turns the feature off. |
| `port_range` | The ports the apps may use. Each app gets the first one that no other running app holds and nothing else listens on. |
| `ready_path` | The path the runtime requests until the app answers. Any HTTP status counts as an answer. |
| `ready_timeout_seconds` | How long to wait for that answer before the start fails. |
| `browser` | The MCP server that gives the final QA reviewer a browser: `playwright`, `chrome-devtools` or `none`. |

## Commands

| Command | What it does |
|---|---|
| `jotta app start [--name <name>] [--cwd <checkout>]` | Starts `app.start` in the checkout, the project root by default, and waits until it answers. Prints the name, URL, port, process and log. An app that is already running is reused. |
| `jotta app status` | Lists the running apps, with whether each process runs and answers HTTP. |
| `jotta app logs <name> [--lines <n>]` | Prints the compact log: the error lines, or else the last lines, at most 40 by default, and the path of the full log. |
| `jotta app stop <name>` or `jotta app stop --all` | Stops the app and the processes it started, and removes it from the registry. |

An app's name defaults to the checkout's folder name, or `main` for the project root, so `jotta app start --cwd ../worktrees/f01` runs as `f01`. The registry lives in the control root, `.jotta/runtime/state/apps.json`, so the apps of every worktree are listed in one place. Each app writes its output to `.jotta/runtime/logs/app/<name>.log`.

When the app exits or does not answer in time, `start` stops it, exits with code 1 and prints the reason with the compact log. Without `app.start` it exits with code 2 and says how to set it.

## Final QA in the browser

When `app.start` is set, [`jotta loop`](./loop.md) starts the app before the final QA review of a scope, as `<scope>-final-qa`, and stops it when the review ends. The reviewer's prompt names the app's URL and log, and asks it to check every acceptance criterion about the UI in the running app and to record each check in the review's `ui_checks`:

```json
{
  "verdict": "approved",
  "blocking_findings": [],
  "ui_checks": [
    {"criterion": "the home page lists the tasks", "steps": ["open http://127.0.0.1:4100/"], "result": "passed", "evidence": "the list shows 3 tasks"}
  ]
}
```

A failed UI check is a blocking finding, so the verdict becomes `changes-requested` and the scope fails. The loop records the app and the count of UI checks, total and failed, in the scope checks of `loop.json`. When the app cannot start, the reviewer is told so, with the log, and must report the UI criteria that need it as blocking.

The browser comes from an MCP server the loop adds only to the reviewer's run:

| Agent | How the server is added |
|---|---|
| Claude Code | `--mcp-config .jotta/runtime/mcp/<browser>.json` and `--allowedTools mcp__<browser>`, so the browser tools need no approval |
| Codex | `-c mcp_servers.<browser>.command=...` and `-c mcp_servers.<browser>.args=[...]` |

Both servers run with `npx` in headless and isolated mode, so the machine needs Node.js. With `browser: none` the reviewer gets no browser and checks the pages it can fetch.

## Limits

- The app runs on the machine, without isolation from other processes, with the same permissions as `jotta`.
- The runtime starts the command and stops it; it does not install dependencies or start a database. Put those in the init script (see [workflows](./workflows.md)) or in `app.start` itself.
- An agent outside the loop needs its own browser MCP configuration to navigate the app.
