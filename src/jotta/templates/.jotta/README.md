# Jotta v0.5

A local-first, spec-driven harness with progressive context, lean autonomous execution, preserved manual workflows and Orca-managed GitHub worktrees.

## Start

1. Install the `jotta` package.
2. Run `jotta install` in the project root to copy the harness, create local folders and add Git exclusions.
3. Write or revise `.planning/PRD.md` with `prd-writer`.
4. Configure project commands in `.jotta/sensors/computational/gates.json`.
5. Run `jotta doctor`.
6. Copy a prompt from `.jotta/prompts/` or ask in natural language.

## Profiles

- `manual-classic`: preserved interviews, G1 to G4 and the original detailed skills.
- `lean`: autonomous default, compact context, smoke validation per feature and one final semantic review.
- `strict`: exhaustive validation and review per feature.

High-risk lean work is elevated to strict by `prepare` and reported before implementation.

## Main requests

```text
Implement the complete product using lean with GitHub.
Implement F03 using manual-classic.
Classify and implement this bug locally.
Run final QA for the product.
Resume the recorded run.
Show harness status.
```

## Internal commands

The agent normally calls these:

```text
jotta doctor
jotta sync-tasks
jotta prepare F03 --profile lean --interaction autonomous --destination github --scope product
jotta quality smoke
jotta checkpoint --task F03 --status completed --evidence <receipt>
jotta finish --status merged --merge-sha <sha> --cleanup --worktree-clean
```

Autonomous GitHub `prepare` launches the required Orca worktree and visible terminal automatically. Use `--defer-worktree` only for inspection or an external launcher. If Orca is unavailable, the run blocks instead of writing in the main checkout.

## Lean lifecycle

```text
prepare first feature and create one delivery worktree
-> generate missing spec
-> implement one feature
-> compact smoke receipt
-> compact semantic commit
-> checkpoint and prepare next feature in the same worktree
-> full quality and final QA for the scope
-> one cumulative PR, green CI and merge commit
-> verified cleanup
```

Full logs live under `.jotta/runtime/logs/` and are not inserted into model context by default. Screenshots are created only for UI acceptance or explicit request.

## Learnings

When the `Stop` hook lets a turn end, Jotta turns the session's hook blocks, quality failures that repeat, tasks that failed before completing and your corrections into learning proposals. They stay `provisional` until you review them:

```text
jotta learn list
jotta learn approve L-1a2b3c4d --learning "Use pnpm, never npm."
jotta learn reject L-5e6f7a8b --reason "one-off"
```

`approve` writes the entry to `.jotta/memory/learnings.md` as `confirmed`, with your edits, and agents follow only confirmed entries. A rejected proposal is never reopened. The hook keeps the agent from approving, rejecting or editing the file.

For a preference or lesson that holds in any project, approve it with `--global`. It goes to `~/.jotta/learnings.md` (`$JOTTA_HOME/learnings.md` when set), and `jotta prepare` puts the relevant ones in each task's context packet. `--tags python,uv` limits it to tasks whose PRD excerpt, spec or detected stack mention one of the tags; without tags it reaches every task. `jotta learn list --global` shows them.

## Autonomous runs in a container

Run `jotta loop` and other unattended work inside the reference container. `jotta devcontainer init` writes `.devcontainer/`: only the workspace is mounted, the Docker socket and host credentials stay out, every capability is dropped, the agent runs as `node`, and only the agents' API keys pass from the host. `--network restricted` limits outbound traffic to `.devcontainer/allowed-domains.txt`. `jotta devcontainer check` and `jotta doctor` report an edit that breaks these rules, and the hook stops the agent from changing `.devcontainer/`.

## MCP servers

`jotta install` asks, on a terminal, whether to add three optional MCP servers to `.mcp.json`: `docs` (Context7, library documentation), `github` (GitHub's server, with the token read from `GITHUB_PERSONAL_ACCESS_TOKEN`) and `browser` (Playwright or Chrome DevTools, from `app.browser`). Pass `--mcp <name>`, `--mcp all` or `--no-mcp` to skip the questions, or add them later with `jotta mcp add <name>`. Servers already in `.mcp.json` are kept. `.jotta/guides/operations/mcp.md` says when the agents use each one.

## Run the app

Set `app.start` in `config.yaml` to the command that serves the app, with `{port}` where the port goes; the port is also in `PORT`. `jotta app start [--cwd <worktree>]` runs it on a free port of `app.port_range`, so each worktree has its own, and waits until `app.ready_path` answers. `jotta app status`, `jotta app logs <name>` and `jotta app stop <name>` inspect and stop it. At the end of a scope, `jotta loop` starts the app for the final QA reviewer and gives it the browser MCP server named in `app.browser` (`playwright`, `chrome-devtools` or `none`).

## Configure quality

Example:

```json
{
  "profiles": {
    "smoke": ["npm run typecheck", "npm run test -- --runInBand"],
    "feature": ["npm test"],
    "full": ["npm run lint", "npm run typecheck", "npm test"]
  }
}
```

Use commands appropriate to the project. An empty profile returns `skipped`, never a false pass.

The optional `maintainability` profile holds the slower gates: a minimum coverage, mutation testing and architecture rules (import-linter for Python, dependency-cruiser for JavaScript). `jotta detect-stack --maintainability` fills it with the tools the project already uses, with `maintainability.coverage_min` as the Python coverage minimum. To make `strict` require it, list it in `gates.json`:

```json
"completion": {
  "profiles": { "lean": "smoke", "strict": "feature", "manual-classic": "feature" },
  "also_required": { "strict": ["maintainability"] }
}
```

The `Stop` hook then refuses to end a strict task until both `feature` and `maintainability` passed after the last edit. `jotta doctor` warns when a required profile has no commands.

## Budget gate

The runtime checks `.jotta/policy/budget.json` before and after each feature. Provider usage can be recorded when the platform exposes it. At the human-gate threshold, execution stops until an explicit scoped authorization is recorded. The hard stop cannot be overridden by the harness.

## Recovery

Blocked, dirty, unmerged or unverifiable worktrees are preserved. Inspect `current-run.json`, the Orca workspace and compact receipts before resuming. Cleanup never uses force by default.
