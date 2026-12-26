# Design decisions

Architecture decision records (ADRs) explain why Jotta is built the way it is. Each record states the context, the decision, the alternatives that were rejected and the consequences that follow.

| ADR | Decision | Status |
|---|---|---|
| [0001](./0001-json-as-source-of-truth.md) | JSON files are the source of truth for run state | Accepted |
| [0002](./0002-lean-as-default-profile.md) | `lean` is the default profile for autonomous work | Accepted |
| [0003](./0003-no-langgraph-redis-vector-memory.md) | No orchestration framework, external store or vector memory | Accepted |
| [0004](./0004-merge-commit-strategy.md) | Pull requests merge with a merge commit | Accepted |
| [0005](./0005-own-eval-runner.md) | The evals run with a small runner of our own, not Inspect or promptfoo | Accepted |
| [0006](./0006-keyword-risk-classifier.md) | The risk classifier stays a keyword list, measured against a labeled dataset | Accepted |
| [0007](./0007-claude-code-plugin-marketplace.md) | Claude Code gets a plugin from a marketplace in this repository | Accepted |
| [0008](./0008-file-memory-over-mem0.md) | The file memory stays, measured against mem0 | Accepted |

## Writing a new record

Copy the [template](./template.md) to the next free number, such as `0005-short-title.md`. A record is never edited to change its decision: a new record supersedes it, and the old one changes its status to `Superseded by 000N`.
