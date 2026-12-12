# Guides and sensors

The harness controls an agent in two directions. Guides act before the agent works, so it does the right thing the first time. Sensors check the result afterwards, so mistakes are caught and fed back. Sensors are either computational (deterministic commands) or inferential (a model reviewing with a rubric).

## Guides

| Guide | Location | Purpose |
|---|---|---|
| Index | `AGENTS.md` | Routes each request to the smallest set of documents |
| Manual | `.jotta/AGENT-MANUAL.md` | Request resolution, runtime cycle, roles and completion rules |
| Workflows | `.jotta/workflows/` | Product, change and quality procedures |
| Skills | `.jotta/skills/` | Contracts for PRD, specs, implementation, commits, change intake and QA |
| Rules | `.jotta/guides/rules/` | Git, commits, security, text, comments and planning artifacts |
| Conventions | `.jotta/guides/conventions/project.md` | The project's stack, structure and recurring decisions |
| Templates | `.jotta/guides/templates/` | Spec, plan, change request, commit plan, review report and pull request |
| Policy | `.jotta/policy/` | Permissions, human gates, budget and model routing |
| Memory | `.jotta/memory/learnings.md` | Durable learnings a person confirmed from the [proposals](./learnings.md) |

## Computational sensors

| Command | Checks |
|---|---|
| `jotta doctor` | Required files, valid JSON, skill frontmatter and references, model routing, Orca availability |
| `jotta validate-prd` | Feature table, duplicate IDs, priorities and missing dependencies |
| `jotta gate text` | Forbidden dash characters in tracked text files |
| `jotta gate staged` | Local-only harness files and `.gitkeep` in the staging area |
| `jotta gate branch` | Branch name format |
| `jotta gate commit` | Conventional commit format and forbidden text such as AI attribution or planning IDs |
| `jotta quality <profile>` | The project's own commands from `gates.json`, with a compact receipt |
| `jotta detect-stack` | Recognizes the project's stack and fills the quality profiles that are still free |
| `jotta budget check` | Budget thresholds; see [budget and routing](./budget-and-routing.md) |
| `jotta hook pre-tool-use` | Force pushes, hard resets, branch protection bypasses, secret reads and deletions outside the project, before the tool runs; see [hooks](./hooks.md) |
| `jotta hook post-tool-use` | The `smoke` profile after a code edit, debounced, with the compact receipt fed back to the agent on failure |
| `jotta hook stop` | An active task's quality receipt before the agent ends its turn |
| `jotta prepare` | A new task only after a green, current smoke receipt; see [green smoke before a new task](./hooks.md#green-smoke-before-a-new-task) |
| `jotta session start` and `jotta hook session-start` | The init script and the `smoke` profile at the start of a session, with the progress and the recent commits; a red project is fixed first |

`.jotta/sensors/computational/pre-commit-config.example.yaml` shows how to run the staged and text gates as pre-commit hooks.

### Quality profiles from the stack

`jotta install` and `jotta detect-stack` also write the [init scripts](./hooks.md#init-scripts) of the session start. They read the manifests, lock files and tool configuration at the project root and suggest commands for the three profiles:

| Stack | Recognized by | `smoke` | `feature` adds | `full` adds |
|---|---|---|---|---|
| Node | `package.json`; npm, pnpm or yarn from `packageManager` or the lock file | the `lint` and `typecheck` scripts, or `tsc --noEmit` for TypeScript | the `test` script | the `build` script |
| Python | `pyproject.toml`, `setup.py`, `setup.cfg` or `requirements*.txt`; uv, poetry or pip from the lock file | `ruff check` and `mypy` when configured, otherwise `compileall` | `pytest` when configured | `ruff format --check` |
| Go | `go.mod` | `go vet ./...` | `go test ./...` | `go build ./...` |
| Rust | `Cargo.toml` | `cargo check --all-targets` | `cargo test` | `cargo fmt --check`, `cargo build` |

Each profile includes the previous one. Commands run through the detected manager, such as `pnpm run lint` or `uv run pytest -q`. A tool is suggested only when the project shows it uses it; detection never runs the project's tools.

A suggestion fills a profile only when the profile is empty or still holds the previous suggestion, which is recorded in the `detected` section of `gates.json`. A profile you edited is kept and reported in `kept`. `jotta doctor` warns when a profile can be filled or has no commands, and `jotta detect-stack --dry-run` shows the suggestion without writing it.

### Maintainability gates

The optional `maintainability` profile checks what the tests alone do not: how much of the code they cover, whether they catch changes to it, and whether the code respects its architecture. `jotta detect-stack --maintainability` fills it, under the same rule as the other profiles, with the tools the project already uses:

| Stack | Coverage | Mutation testing | Architecture rules |
|---|---|---|---|
| Python | `pytest --cov --cov-fail-under=<min>` with `pytest-cov`, or `coverage run` and `coverage report --fail-under=<min>` | `mutmut run` | `lint-imports`, when import-linter contracts exist |
| Node | the `coverage` script, or `vitest run --coverage` with a `@vitest/coverage-*` package, or `jest --coverage` | `stryker run` | `depcruise --config <file> .`, when a dependency-cruiser config exists |

`maintainability.coverage_min` in `gates.json`, 80 by default, is the minimum of the Python commands; JavaScript tools read their thresholds from their own config. The profile runs with `jotta quality maintainability`, or when a run profile requires it through `completion.also_required`:

```json
"completion": { "also_required": { "strict": ["maintainability"] } }
```

The [`Stop` hook](./hooks.md#jotta-hook-stop) then also needs a passing `maintainability` receipt, written after the last edit, before a strict task ends. `jotta doctor` warns when a required profile does not exist or has no commands. Mutation testing is slow, so keep it out of the profile when a task cannot wait for it.

### Compact receipts

`jotta quality` stores each command's full output under `.jotta/runtime/logs/` and writes a receipt to `.jotta/runtime/receipts/`. The receipt keeps the exit code and at most the configured number of lines, preferring lines that look like errors, and states how many lines were omitted. The model reads the receipt and opens the full log only when it needs to.

## Inferential sensors

Review rubrics live in `.jotta/sensors/inferential/`: spec, code, architecture, pull request and commit plan. The `final-qa` skill uses them for final or high-risk review. Reviewers are read-only, separate findings into blocking, important and suggestions, and need observable evidence for blocking findings.

## Human gates

`.jotta/policy/human-gates.md` lists the situations where the agent stops, records the blocker and asks for a decision. They include destructive database migrations, production deployment, paid external services, missing credentials, authentication, payment and personal data changes, force pushes, branch protection bypass, ambiguous requirements, PRD changes that affect completed features, unresolved merge conflicts, the budget threshold and an unavailable required model. An approval applies only to the gate it answers.
