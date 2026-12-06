# Loop

`jotta loop` works through the ready tasks without a person between them. It runs outside the agent and launches the agent once per attempt, each time as a new process, so every attempt starts from a fresh context instead of a long conversation that fills up.

```bash
jotta loop --agent claude --max-tasks 2
```

## One iteration

1. **Session start.** The loop first runs `jotta session start`. When the init script or the `smoke` profile fails, it stops with status `red` and launches no agent.
2. **Next task.** It picks the first task by priority, then PRD order, whose status is `ready`, `pending` or `in-progress` and whose dependencies are done. Blocked and failed tasks are skipped.
3. **Prepare.** It runs `jotta prepare <task> --interaction autonomous --destination local` with the chosen profile. When `prepare` refuses the task, because of the budget, the routing or a stale smoke, the loop stops with status `blocked`.
4. **Agent.** It launches the agent with a prompt that names the task and its context packet and asks it to implement only that task, not to commit, and to finish with `jotta checkpoint`. On a retry, the prompt also says why the previous attempt failed, with the compact output of the failing command. The prompt goes through stdin.
5. **Gate.** When the agent exits, the loop runs the quality profile the `Stop` hook requires for the task's profile (`smoke` for `lean`, `feature` for `strict`), from the pinned gates, so an edit the agent made to `gates.json` does not count. A profile without commands falls back to `smoke`.
6. **Checkpoint.** When the agent exited cleanly, recorded the task as completed and the gate passed, the loop runs `jotta checkpoint --status completed` with the gate receipt as evidence and moves to the next task.

## Failures and retries

An attempt fails when the agent times out, exits with an error, stops without recording the task as completed, or the gate fails. The loop records the failure in the task's evidence with `jotta checkpoint --status in-progress` and tries again, up to `orchestration.implementation_retries` retries from `config.yaml` (3 by default). After the last attempt the task is checkpointed as `failed` and the loop stops.

A task the agent blocks on a human gate, with `jotta checkpoint --status blocked`, stops the loop at once, without a retry.

## When it stops

| Status | Exit code | Why |
|---|---|---|
| `completed` | 0 | No task is ready, or `--max-tasks` tasks were completed |
| `red` | 1 | The session start found the project broken |
| `blocked` | 1 | `prepare` refused a task, the agent hit a human gate, or the budget guard stopped the run after a task |
| `failed` | 1 | A task failed every attempt |

The loop prints its state and keeps it in `.jotta/runtime/state/loop.json`: the settings, every attempt with its outcome, model, exit code, duration, gate receipt and log, the completed tasks and the reason it stopped. The output of each attempt goes to `.jotta/runtime/logs/loop/<start time>/<task>-<attempt>.log`.

## Options

| Option | Default | Meaning |
|---|---|---|
| `--agent` | `claude` | `claude` runs `claude -p --output-format json`; `codex` runs `codex exec --full-auto -` |
| `--model` | The route `prepare` resolves | The model of every attempt |
| `--profile` | `defaults.execution_profile` | The profile passed to `prepare` |
| `--retries` | `orchestration.implementation_retries` | Retries of a failed task |
| `--gate` | The completion profile | The quality profile run after each attempt |
| `--timeout` | 3600 | Seconds before an attempt is stopped |
| `--max-tasks` | None | Stop after completing this many tasks |
| `--skip-init` | Off | Do not run the init script at the start |
| `--agent-arg` | None | An extra argument for the agent command; write `--agent-arg=--flag` for one that starts with a dash |

## Permissions

The agent runs with the project's own permissions: the Claude Code settings and the Codex sandbox that `jotta install` generated for the profile. In `claude -p` a tool call those permissions do not allow is refused, since nobody can approve it. To give the agent more room, pass the agent's own flags through `--agent-arg`, for example `--agent-arg=--permission-mode --agent-arg=acceptEdits`, and only in a project you trust.

## Limits

The loop works locally and never commits: each task leaves its changes in the working tree, and the gate receipt of one task vouches for the files the next task starts from. It runs one task at a time and stops at the first task it cannot complete. Stopping on an iteration or budget limit, running a whole wave with its final `full` and `final-qa` checks, and a run summary come later.
