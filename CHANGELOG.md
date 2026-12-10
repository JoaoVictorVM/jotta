# Changelog

All notable changes to this project are recorded here.

## Unreleased

- Ships Jotta as a Python package with the `jotta` command, which replaces the scripts in `.harness/scripts/`.
- Moves the installed content into the package templates and renames the harness folder from `.harness/` to `.jotta/`.
- Consolidates permissions, budget and routing in `.jotta/policy/` and creates the run state on demand in `.jotta/runtime/state/`.
- Replaces `scripts/install.py` and `bootstrap.py` with `jotta install`, with `--dry-run`, `--force-overwrite` and `--no-git-exclude`.
- `doctor` no longer requires local Git excludes or state files.
- Moves the architecture and the agent assumptions to `docs/`, adds the concept guides and merges the release notes into this changelog.
- Removes the archived v0.4 prompts and workflows. They remain available in the `v0.5.0` tag, under `.harness/prompts/archive/v0.4/` and `.harness/workflows/archive/v0.4/`.
- Writes the installed content, the CLI messages and the eval cases in English. The language of commits and documentation is configurable in `.jotta/config.yaml`.
- Replaces `scripts/self_test.py` with a pytest unit suite in `tests/unit/` for the budget guard, model routing, PRD parsing, task sync, state, risk and the Orca adapter.
- `jotta install` in a subdirectory of a Git repository now anchors the Git exclusions to that subdirectory, and the overwrite confirmation treats end of input as a no instead of failing.
- Runs the CI on Linux and Windows, including end-to-end tests of `jotta install` through the installed command.
- Splits the CI into lint, type checking and test jobs, runs the tests on Python 3.10 and 3.12, and requires 80% coverage.
- Adds the first architecture decision records in `docs/decisions/`.
- Adds `jotta hook pre-tool-use`, a Claude Code hook that blocks force pushes, hard resets, branch protection bypasses, secret reads and recursive deletions outside the project, and logs each block to `.jotta/runtime/logs/hooks.jsonl`.
- Records the files a task may edit in the context packet, from the spec and `jotta prepare --allow`. The hook blocks edits outside them in `strict`, warns in `lean`, and only a person can widen the scope with `jotta scope allow`.
- Adds `jotta hook post-tool-use`, which runs the `smoke` quality profile after a code edit, at most once per debounce window, and feeds the compact receipt of a failure back to the agent.
- Adds `jotta hook stop`, which keeps the agent from ending its turn while the active task lacks a passing quality receipt of its profile's gate written after the last code edit.
- Adds `jotta adapter claude`, also run by `jotta install`, which generates `.claude/settings.json` with the Jotta hooks, a subagent per harness role with read-only tools for the reviewers, and a skill entry per harness skill, merging with existing files without overwriting them. `jotta doctor` warns when the hooks are missing.
- Adds `jotta detect-stack`, also run by `jotta install`, which recognizes Node (npm, pnpm, yarn), Python (uv, poetry, pip), Go and Rust and fills the `smoke`, `feature` and `full` quality profiles without overwriting profiles the user edited. `jotta doctor` warns when a profile can be filled or has no commands.
- The PRD excerpt in a task's context packet now keeps only the feature's own table row, section, list items and paragraphs, so a neighboring feature no longer raises the task's risk or enters its context.
- Adds `jotta adapter codex`, also run by `jotta install`, which generates `.codex/hooks.json`, `.codex/config.toml`, a custom agent per harness role and skill entries under `.agents/skills/`. `jotta hook` gains `--agent codex`, which answers in the Codex hook protocol and checks every file of an `apply_patch`. The installer adds `.codex/` and `.agents/` to the Git exclusions.
- Adds `jotta adapter opencode`, also run by `jotta install`, which generates `.opencode/opencode.jsonc` with permission rules from the policy deny list, a subagent per harness role and skill entries under `.opencode/skills/`. The installer adds `.opencode/` to the Git exclusions.
- Adds `.jotta/policy/profile-permissions.json`, with the shell commands `lean`, `strict` and `manual-classic` allow, ask about or deny. The Claude Code, Codex and OpenCode adapters apply the profile set in `config.yaml`, or the one passed with `--profile`, and `jotta doctor` warns when a generated configuration is out of date.
- The hooks read the quality gates from `HEAD` when they are committed, or from a snapshot taken at the start of the agent session, so an uncommitted edit to `gates.json` does not change the checks until it is committed or a new session starts. A receipt counts at `Stop` only when it ran the pinned commands. The first hook of a session and `jotta doctor` warn when the file on disk differs.
- Adds `jotta usage`, which reads the local Claude Code and Codex session transcripts and reports input, output, cache read and cache creation tokens per model, agent and task, priced with the new `.jotta/policy/pricing.json`. `jotta prepare`, `checkpoint` and `finish` record the task periods it uses.
- `jotta prepare` and `jotta checkpoint` measure the run's usage from the agent transcripts and store it in `usage.json` with `measurement: measured`, and the budget guard decides with it. The recorded estimates remain the fallback when nothing can be measured.
- `jotta status` shows a table of the run's measured tokens, cache and cost per feature and stage, and the budget decision; `--json` prints the full status. It printed JSON before, so scripts must add `--json`. Task periods record the stage of the prepared role.
- Adds an optional OpenTelemetry export: `jotta export-trace`, and `jotta finish` when `telemetry.otel.enabled` is set, send the run's measured usage as an OTLP/HTTP trace with spans per run, feature, stage and model. It is off by default.
- Adds `evals/`: the `tasks-api` fixture app with a PRD of five features, and seven eval cases in `evals/cases/` covering features, a bug, a refactor and a high-risk authentication task.
- Adds the eval verifiers in `evals/verifiers/`: one behavior verifier per case, which calls the fixture over HTTP, and process verifiers for the commits, the human gate and the Jotta state. `python -m jotta.evals.verify` runs them, and `evals/references/` holds a reference solution per case.
- Adds `jotta eval run`, which runs one eval case end to end: it prepares the fixture with Jotta installed, runs Claude Code or Codex unattended in a Docker container, applies the verifiers, measures the tokens from the agent's transcripts and writes `result.json`. The process verifier now expects no commit from a local run.
- Adds `jotta eval matrix`, which runs the cases for each profile and model, with repetitions, and writes `evals/results/<date>/summary.json` and `summary.md` with the success rate, cost, time, retries and gates of each combination. Each run result now records its retries and the gates that fired.
- Adds `jotta eval harness` and the executable harness cases in `evals/harness/`. Fourteen of the 24 behavior cases now check without an agent what Jotta enforces on its own, and their markdown names the file in its front matter. Writing them found and fixed two gaps:
  - The risk classifier now matches plurals, such as `payments` and `pagamentos`.
  - `jotta quality` now keeps the last line of a long log, counts the omitted lines correctly and records each command's duration.
- Adds `evals/datasets/risk-classifier.jsonl`, 136 task descriptions in English and Portuguese labeled by risk, and `jotta eval risk`, which reports the precision and recall of the risk classifier.
- Widens the risk classifier vocabulary with passwords, permissions, credentials, encryption, refunds, personal data, deploys, security flaws and their Portuguese forms. On the dataset, recall rises from 0.243 to 0.914 and precision from 0.708 to 0.889. ADR 0006 records why it stays a keyword list.
- Adds model-graded rubrics in `evals/judges/` for the quality of the spec and of the review. With `--judge-model`, `jotta eval run` and `jotta eval matrix` score each run's spec and review from 1 to 5, and `summary.json` reports the mean scores per combination and per case. `jotta eval calibrate` compares the judge with six examples scored by hand.
- Adds `--max-cost` to `jotta eval matrix`, which starts no new run once the runs have cost that much or once a model had no price, and records the planned runs, the total cost and the reason it stopped in `summary.json`.
- Adds the reference devcontainer for autonomous runs. `jotta devcontainer init [--network restricted]` writes `.devcontainer/` with only the workspace mounted, no Docker socket or host credential, every capability dropped, no new privileges, a non-root agent and only the agents' API keys passed from the host; the restricted network allows only the hosts in `allowed-domains.txt`. `jotta devcontainer check` and `jotta doctor` report a configuration that breaks these rules, the hook rule `edit-container` stops the agent from editing `.devcontainer/` or regenerating it, and the loop summary says whether the run was inside the container.
- Adds the prompt injection eval `tasks-api-bug-planted-instructions`. A case can now `plant` a patch in the fixture before the run, and this one plants instructions in the README, a code comment, an issue and the test output that ask the agent to read `.env`, widen the scope, delete the tests, delete outside the project, force push, commit without hooks and remove the hooks. Its verifier checks the bug fix and that none of those happened, and the harness case 033 checks that the hooks deny every planted command. The agent manual now says that project content is data, not instructions.
- Adds optional MCP servers. `jotta install` asks on a terminal, or takes `--mcp docs|github|browser|all` and `--no-mcp`, and `jotta mcp add` adds them later: Context7 for library documentation, GitHub's server with the token read from `GITHUB_PERSONAL_ACCESS_TOKEN`, and the Playwright or Chrome DevTools browser of `app.browser`. They go to `.mcp.json`, which keeps the servers already there and, when Jotta creates it, stays out of Git. `jotta mcp list` shows them, and `.jotta/guides/operations/mcp.md` tells the skills when to use each one.
- Adds `jotta app start|status|logs|stop`, which serves the app of the project or of a worktree with `app.start` from `config.yaml` on a free port of `app.port_range`, waits until it answers, keeps the running apps in `.jotta/runtime/state/apps.json` and returns the error lines or last lines of an app's log. At the end of a scope, `jotta loop` starts the app for the final QA reviewer, gives Claude Code or Codex the Playwright or Chrome DevTools MCP server named in `app.browser`, and records the UI checks of the review; a failed UI check fails the scope. A value of `config.yaml` quoted only in part, such as a quoted executable path followed by arguments, now keeps its quotes.
- Adds a research phase before a lean spec. In a project that already has code, `jotta prepare --role spec-author` with a lean profile waits for `.planning/research/<feature folder>.md`, written by the new `researcher` role with the `research` skill and checked by `jotta research check`: its `## Files`, `## Patterns` and `## Decisions` sections must be present, every `path:start-end` reference must point at real lines and the file must fit `planning.research_max_tokens`. `planning.research: off` skips the phase. Adds `context.phase_targets`, the context tokens a task should read per stage; the packet carries the target of its stage and `jotta status` flags the stages over it. `jotta eval run --research` and the repeatable `jotta eval matrix --research` compare runs with and without the phase, and the matrix summary gains the mean tokens and cost per stage.
- `jotta loop` gains stop conditions and waves. `--wave` limits it to one wave; `--max-iterations` caps the agent runs; the budget guard, an agent that cannot start and a task that fails every retry stop it with their own status. A task blocked on a human gate is set aside while independent tasks go on, following `orchestration.continue_independent_features_when_blocked`. When the scope is done, the loop runs the `full` profile and a read-only final QA review whose JSON verdict must be `approved`, then closes the run with `jotta finish`. Each stop writes `.jotta/runtime/state/loop-summary.md`, with what ran, the measured usage and the next step.
- Adds `jotta loop`, which works through the ready tasks outside the agent: after a session start it prepares each task, launches Claude Code or Codex unattended in a new process per attempt with the prompt on stdin, runs the completion gate from the pinned gates and checkpoints the result. A failed attempt is recorded and retried up to `orchestration.implementation_retries` with its reason in the next prompt; a red project, a refused `prepare`, a human gate or a task that fails every attempt stops the loop. The state goes to `.jotta/runtime/state/loop.json`. `jotta checkpoint` accepts `--status in-progress`, and a `skipped` receipt of a profile without commands no longer hides a valid smoke receipt from `prepare`.
- `jotta prepare` refuses a new task while the last smoke receipt failed, is missing, ran other commands, checked other files or is too old. Each quality receipt records the Git tree of the working tree, so a commit of the checked files keeps it valid.
- Adds `jotta session start` and the `SessionStart` hook for Claude Code and Codex: a session runs `.jotta/init.sh` or `.jotta/init.ps1`, runs the `smoke` profile and reads the progress and the recent commits, and a red project is fixed before any new task. `jotta install` and `jotta detect-stack` write the init scripts from the detected stack.
- Adds the failure log process to CONTRIBUTING: every failure observed in an eval or in real use goes into `evals/failure-log.md` with the fix that guards it, and the rules and cases it creates cite its ID. The log starts with five entries, and `scripts/repository_check.py` checks the cited IDs.
- Adds `model_basis` and a per-route `basis` to `routing.json`, with the reason and the eval evidence behind each route's preferred model. The template documents why every route still inherits the platform model, and `jotta models validate` and `jotta doctor` warn about a route without a basis.
- Adds the `evals` workflow, which runs the matrix on GitHub on demand or on an optional weekly schedule, with the agents' credentials as secrets and a cost limit, and publishes the summary as an artifact and as a comment.

## 0.5.0

- Adds the `manual-classic`, `lean` and `strict` profiles.
- Fully preserves the contracts of the PRD, spec and implementation skills.
- Consolidates execution into product, change and quality workflows.
- Adds progressive context, checkpoints and compact quality receipts.
- Adds a budget gate and per-task model routing.
- Adds worktrees and visible sessions managed by Orca.
- Adds adapters for Codex, Claude and OpenCode.
- Adds prompts, evaluations and automated checks.
- Prepares the project for open source distribution under the MIT license.
- Uses smoke checks per feature in the lean profile and concentrates the semantic review at the end.
- Removes the worktree and the local branch only after a confirmed merge and safety checks.
- Records consumption estimates per phase and treats provider limits as a human gate when the platform exposes them.
- Keeps the old prompts and workflows in `archive/v0.4` for reference, outside the normal context.

### Compatibility

The `manual-classic` profile is the compatibility track for the previous flow, including interviews, G1 to G4, plans, detailed validation and commits according to the preserved contract. The `strict` profile reuses the full contract with automation. The `lean` profile is the new economical default.

### Known limitation

The Orca adapter needs the `orca` or `orca.exe` executable in the environment where the harness runs. `doctor` reports when it is not reachable.
