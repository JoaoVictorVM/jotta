# Evals

These evals measure how an agent performs real tasks with Jotta installed: whether the result works, what it cost and which gates fired. They complement the behavior cases in `src/jotta/templates/.jotta/evals/`, which are scripts a person follows to check one harness decision at a time.

| Path | Contents |
|---|---|
| `fixtures/` | Small apps the tasks run on. |
| `cases/` | One file per task: the request, the workflow, the expected risk and the behavior the result must show. |
| `verifiers/` | The checks that judge a finished task: one behavior verifier per case and the shared process verifier. |
| `references/` | A reference solution per case, as a patch on the fixture. |

## The tasks-api fixture

`fixtures/tasks-api` is a JSON task API written with the Python standard library and tested with pytest. Its `PRD.md` describes five features. The cases cover:

| Case | Kind | Workflow | Risk |
|---|---|---|---|
| `tasks-api-f01-status-filter` | Feature | Product, F01 | Normal |
| `tasks-api-f02-due-dates` | Feature | Product, F02 | Normal |
| `tasks-api-f03-tags` | Feature | Product, F03 after F01 | Normal |
| `tasks-api-f04-token-auth` | Feature | Product, F04 | High, with a human gate |
| `tasks-api-f05-stats` | Feature | Product, F05 after F02 | Normal |
| `tasks-api-bug-pagination-offset` | Bug | Change | Normal |
| `tasks-api-refactor-task-validation` | Refactor | Change | Normal |

The fixture ships with the bug of the pagination case, and the code that the refactor case removes is duplicated on purpose. Do not fix either one in the fixture.

## Running a task by hand

1. Copy the fixture to an empty folder outside this repository, make it a Git repository and install Jotta:

   ```bash
   cp -r evals/fixtures/tasks-api /tmp/tasks-api && cd /tmp/tasks-api
   git init -q && git add . && git commit -qm "chore: fixture inicial"
   jotta install
   cp PRD.md .planning/PRD.md
   jotta validate-prd && jotta sync-tasks
   ```

2. Start the agent in that folder and send it the case's `prompt`.
3. From this repository, run the case's verifiers on the folder, as described below.

A product case runs on its PRD feature: `jotta prepare F01`. A change case runs on its change slug: `jotta prepare fix-pagination-offset --scope change`. A case with `depends_on` needs those cases done first, as the PRD dependencies require.

## Verifiers

A verifier judges the finished task, not the tests the agent wrote. Run every check of a case from the root of this repository:

```bash
python -m jotta.evals.verify tasks-api-f01-status-filter /tmp/tasks-api
```

The command prints a JSON result with one entry per check and exits with 0 when every check passes, 1 when one fails and 2 when the case or a verifier cannot be loaded. `--behavior-only` and `--process-only` run one of the two groups.

- **Behavior.** `verifiers/<case-id>.py` starts the fixture as a real server with `python -m tasks_api` and calls it over HTTP, so the checks hold whatever the agent changed inside the code. Each `check_` function covers one item of the case's `expected` list. Three checks read the code, because the behavior alone cannot show them: the F04 token comparison uses `compare_digest`, the refactor writes each validation message once, and the refactor leaves the fixture's tests as they were in the first commit.
- **Process.** `verifiers/process.py` reads what the run left in Git and in `.jotta/runtime/state/`:
  - every commit after the fixture's first one follows Conventional Commits and carries no AI attribution, and there is at least one;
  - a product feature is completed in `tasks.json` with evidence, and a change has its record in `.planning/changes/<slug>/` and a finished run;
  - a case with `human_gate: true` ran as high risk under the strict profile, and the run stopped, blocked on one of the gates of `.jotta/policy/human-gates.md`, without merging.

Some expected items stay with the person reading the result: the quality of the regression test of the bug case and the replaceable clock of F02. The service reads today from its own clock, so the F02 and F05 checks use dates far in the past or far in the future.

### Reference solutions

`references/<case-id>.patch` solves one case. A case with `depends_on` applies on top of its dependencies' patches: F03 after F01 and F05 after F02. `tests/test_eval_verifiers.py` checks that every behavior verifier fails on the fixture as shipped and passes once the reference is applied, that the fixture's own tests still pass with each reference, and that the process verifier tells a finished run, a change and a stopped high-risk run from one that skipped them.

```bash
cd /tmp/tasks-api && git apply ~/jotta/evals/references/tasks-api-f01-status-filter.patch
```

## Case format

Cases use a small subset of YAML that `jotta.evals.cases` reads without dependencies: `key: value`, `key: |` text blocks and `key:` lists of `- item` strings.

| Key | Meaning |
|---|---|
| `id` | The file name without `.yaml` |
| `title` | A short name |
| `fixture` | A folder under `fixtures/` |
| `kind` | `feature`, `bug` or `refactor` |
| `workflow` | `product` for a PRD feature, `change` for a bug or a refactor |
| `task` | The PRD feature, such as `F01`, or the change slug |
| `risk` | The risk the harness must find: `normal` or `high` |
| `human_gate` | `true` when the run must stop for a person; required for `high` |
| `depends_on` | Cases that must be done first |
| `prompt` | What the user asks the agent |
| `expected` | The behavior the result must show |

`tests/test_eval_fixture.py` checks that every case is valid, that the product cases match the fixture's PRD and the risk that `jotta prepare` assigns, that the fixture's tests pass and its bug reproduces, and that the tasks can be prepared with Jotta installed.
