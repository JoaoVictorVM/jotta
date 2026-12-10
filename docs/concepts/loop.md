# Loop

`jotta loop` works through the ready tasks without a person between them. It runs outside the agent and launches the agent once per attempt, each time as a new process, so every attempt starts from a fresh context instead of a long conversation that fills up.

```bash
jotta loop --agent claude --wave 1
```

## One iteration

1. **Session start.** The loop first runs `jotta session start`. When the init script or the `smoke` profile fails, it stops with status `red` and launches no agent.
2. **Next task.** It picks the first task of the scope by priority, then PRD order, whose status is `ready`, `pending` or `in-progress` and whose dependencies are done. The scope is the wave given with `--wave`, or every task. Blocked and failed tasks are skipped.
3. **Prepare.** It runs `jotta prepare <task> --interaction autonomous --destination local` with the chosen profile, which also applies the budget guard to the measured usage of the run.
4. **Agent.** It launches the agent with a prompt that names the task and its context packet and asks it to implement only that task, not to commit, and to finish with `jotta checkpoint`. On a retry, the prompt also says why the previous attempt failed, with the compact output of the failing command. The prompt goes through stdin.
5. **Gate.** When the agent exits, the loop runs the quality profile the `Stop` hook requires for the task's profile (`smoke` for `lean`, `feature` for `strict`), from the pinned gates, so an edit the agent made to `gates.json` does not count. A profile without commands falls back to `smoke`.
6. **Checkpoint.** When the agent exited cleanly, recorded the task as completed and the gate passed, the loop runs `jotta checkpoint --status completed` with the gate receipt as evidence and moves to the next task.

## Failures and retries

An attempt fails when the agent times out, exits with an error, stops without recording the task as completed, or the gate fails. The loop records the failure in the task's evidence with `jotta checkpoint --status in-progress` and tries again, up to `orchestration.implementation_retries` retries from `config.yaml` (3 by default). After the last attempt the task is checkpointed as `failed` and the loop stops. An agent command that cannot start stops the loop at once, without a retry and without marking the task.

## Human gates

A task the agent blocks on a human gate, with `jotta checkpoint --status blocked`, is set aside without a retry. While `orchestration.continue_independent_features_when_blocked` is on, as it is by default, the loop goes on with the tasks that do not depend on it, and stops with status `blocked` once nothing else in the scope is ready. With the option off, the first gate stops the loop.

## End of the scope

When every task of the scope is done, the loop checks the scope as a whole:

1. It runs the `full` quality profile from the pinned gates. A failure stops the loop with status `failed`.
2. It runs `jotta prepare wave-<n>` (or `product`) with the `qa-reviewer` role, and launches the agent as the read-only final QA reviewer. The prompt names the scope, its tasks and the `full` receipt, and asks for the review as JSON in `.jotta/runtime/reviews/<scope>-final-qa.json`, with the `verdict`, the findings and the evidence. Any verdict but `approved`, or no verdict at all, stops the loop with status `failed`. `--no-final-qa` skips this step.
   When `app.start` is set, the loop first starts the app on a port of its own, gives the reviewer the browser MCP server of `app.browser` and asks it to check each UI criterion in the running app, recording them in `ui_checks`. It stops the app when the review ends. See [App and browser QA](./app.md).
3. It closes the run with `jotta finish --status completed-local`.

## When it stops

| Status | Exit code | Why |
|---|---|---|
| `completed` | 0 | The scope is done, and the `full` gate and the final QA passed |
| `limit` | 0 | `--max-tasks` tasks were completed or the agent ran `--max-iterations` times |
| `red` | 1 | The session start found the project broken |
| `blocked` | 1 | A human gate holds a task and nothing else is ready, a task of the scope is still open from an earlier run, or `prepare` refused a task |
| `budget` | 1 | The budget guard refused a task, or stopped the run after one |
| `failed` | 1 | A task failed every attempt, the agent could not start, the `full` gate failed or the final QA did not approve |

The loop prints its state and keeps it in `.jotta/runtime/state/loop.json`: the settings, every attempt with its outcome, model, exit code, duration, gate receipt and log, the completed and blocked tasks, the scope checks and the reason it stopped. Next to it, `loop-summary.md` tells a person what ran, why the loop stopped, the measured tokens and cost from the agents' transcripts, and what to do next. The output of each agent run goes to `.jotta/runtime/logs/loop/<start time>/`.

To resume after a stop, resolve the cause and set the task back with `jotta checkpoint --task <id> --status in-progress --evidence <decision>`, then run the loop again.

## Options

| Option | Default | Meaning |
|---|---|---|
| `--agent` | `claude` | `claude` runs `claude -p --output-format json`; `codex` runs `codex exec --full-auto -` |
| `--model` | The route `prepare` resolves | The model of every agent run |
| `--profile` | `defaults.execution_profile` | The profile passed to `prepare` |
| `--wave` | None | Work only on this wave, then check it with `full` and final QA |
| `--retries` | `orchestration.implementation_retries` | Retries of a failed task |
| `--gate` | The completion profile | The quality profile run after each attempt |
| `--timeout` | 3600 | Seconds before an agent run is stopped |
| `--max-tasks` | None | Stop after completing this many tasks |
| `--max-iterations` | None | Stop after launching the agent this many times for tasks |
| `--no-final-qa` | Off | Skip the final QA review at the end of the scope |
| `--skip-init` | Off | Do not run the init script at the start |
| `--agent-arg` | None | An extra argument for the agent command; write `--agent-arg=--flag` for one that starts with a dash |

## Permissions

The agent runs with the project's own permissions: the Claude Code settings and the Codex sandbox that `jotta install` generated for the profile. In `claude -p` a tool call those permissions do not allow is refused, since nobody can approve it. To give the agent more room, pass the agent's own flags through `--agent-arg`, for example `--agent-arg=--permission-mode --agent-arg=acceptEdits`, and only in a project you trust.

## Isolation

The loop runs the agent unattended, so run it inside the [reference devcontainer](./devcontainer.md). `loop.json` records in `container` whether it ran there, and the summary recommends the container when it did not.

## Limits

The loop works locally and never commits: each task leaves its changes in the working tree, and the gate receipt of one task vouches for the files the next task starts from. It runs one task at a time.
