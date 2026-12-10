# Learnings

`.jotta/memory/learnings.md` holds what agents should remember about a project: preferences, conventions and causes of failure that will come back. Agents follow only its `confirmed` entries. Jotta proposes entries from what went wrong in a session, and a person decides which ones enter the file.

## Where proposals come from

When the `Stop` hook lets a turn end, it reads the signals that are new since the last scan and turns each into a `provisional` proposal in `.jotta/runtime/state/learning-proposals.json`:

| Signal | Read from | Proposed when |
|---|---|---|
| Hook block | `.jotta/runtime/logs/hooks.jsonl` | The `PreToolUse` hook blocked an action, one proposal per rule |
| Repeated quality failure | `.jotta/runtime/receipts/` | The same command failed twice with the same first error line |
| Task retry | `tasks.json` | A task was checkpointed as `failed` or `blocked` and later completed |
| User correction | The session transcript the hook receives | A user message starts like a correction, such as "no", "don't", "instead", "não" or "em vez" |

Each proposal records its title, scope, source, the drafted learning and its evidence: the log line, the receipts, the task or the transcript line. The scan is deterministic: no model writes or judges a proposal.

The scan is incremental and idempotent. It remembers the last hook log line, receipt and transcript line it read. A signal that matches an existing proposal adds evidence and an occurrence instead of creating another one, and a rejected proposal is never reopened. A scan error is reported on stderr and never changes the `Stop` decision.

An agent can also propose a learning that no signal caught:

```bash
jotta learn propose --title "Package manager" --learning "Use pnpm, never npm." --evidence pnpm-lock.yaml
```

`jotta learn scan --transcript <path>` runs the same scan by hand.

## Approving

```bash
jotta learn list                 # the proposals waiting for review; --all adds the decided ones
jotta learn approve L-1a2b3c4d --learning "Use pnpm, never npm." --applies-to "implement-feature"
jotta learn reject L-5e6f7a8b --reason "one-off"
```

`approve` can replace the title, the text and the scope, and writes the entry before the template section of `learnings.md` with `Status: confirmed`, the source marked as approved by a person and up to three pieces of evidence. `jotta session start` tells the agent how many proposals are waiting, so it can remind the user.

Only a person confirms a learning. The hook rule `approve-learning` blocks an agent that runs `jotta learn approve` or `jotta learn reject`, or edits `learnings.md`, and OpenCode receives the same denials in its permissions.

This keeps the memory curated, as [ADR 0003](../decisions/0003-no-langgraph-redis-vector-memory.md) requires: Jotta only drafts from evidence, and nothing reaches the file without review.
