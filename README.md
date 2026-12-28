<a id="readme-top"></a>

<br />
<div align="center">
  <a href="https://github.com/JoaoVictorVM/jotta">
    <img src="https://raw.githubusercontent.com/JoaoVictorVM/jotta/main/assets/jotta-icon.png" alt="Jotta logo" width="160">
  </a>

  <h1 align="center">Jotta</h1>

  <p align="center">
    <b>A structured workflow for AI-assisted development.</b>
    <br />
    From PRD to verified delivery, with progressive context, local state and budget controls.
    <br />
    <a href="https://github.com/JoaoVictorVM/jotta/blob/main/README.pt-BR.md">Português (Brasil)</a>
  </p>

  <p align="center">
    <a href="https://github.com/JoaoVictorVM/jotta/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/JoaoVictorVM/jotta/ci.yml?branch=main&amp;label=ci&amp;style=flat-square"></a>
    <a href="https://github.com/JoaoVictorVM/jotta/blob/main/LICENSE"><img alt="MIT" src="https://img.shields.io/badge/license-MIT-blue?style=flat-square"></a>
    <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-3776AB?style=flat-square">
    <a href="https://github.com/JoaoVictorVM/jotta/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/JoaoVictorVM/jotta?style=flat-square"></a>
  </p>

  <p align="center">
    <a href="#install">Install</a>
    · <a href="#getting-started">Getting started</a>
    · <a href="https://github.com/JoaoVictorVM/jotta/issues">Bugs &amp; ideas</a>
    · <a href="https://github.com/JoaoVictorVM/jotta/blob/main/SECURITY.md">Security</a>
    · <a href="#contributing">Contributing</a>
  </p>
</div>

![How Jotta works: a request gets a profile and a workflow, guides steer the agent, sensors check its work and send failures back, and work that passes is delivered. State is kept in JSON files, and evals turn failures into new guides, sensors or tests.](https://raw.githubusercontent.com/JoaoVictorVM/jotta/main/assets/architecture.svg)

## What Jotta Is

AI coding work needs requirements, a bounded task, the right context and evidence that the result works.

**Jotta connects those steps inside your project.** It provides agent instructions, skills and a Python runtime to move from a PRD to feature specs, implementation, quality checks and delivery. Recoverable state keeps track of the work between sessions.

Planning documents and execution state stay local to the consumer project. Agents still use their configured model providers, and GitHub delivery uses GitHub and Orca.

## What It Does

**Give each task the context it needs**

- Route product, change and validation requests through focused workflows.
- Load compact task packets instead of the entire project history.
- Keep PRDs, specs, plans and memory in the consumer project.

**Make execution recoverable**

- Record tasks, checkpoints and execution status in local JSON files.
- Preserve blocked or unverifiable worktrees for inspection and recovery.
- Use Orca-managed worktrees for autonomous GitHub delivery.

**Control validation and cost**

- Configure smoke, feature and full quality checks for your project.
- Apply budget gates that can stop execution at configured limits.
- Route tasks to OpenAI, Anthropic or the model inherited from the platform.

## Execution Profiles

| Profile | Workflow |
|---|---|
| `manual-classic` | Detailed interviews and human gates G1 to G4. |
| `lean` | Progressive context, smoke checks per feature and final review. The autonomous default. |
| `strict` | Deeper validation and review for each feature. |

High-risk work in `lean` is elevated to `strict` during preparation. See the [profiles](https://github.com/JoaoVictorVM/jotta/blob/main/docs/concepts/profiles.md) and the [concept guides](https://github.com/JoaoVictorVM/jotta/blob/main/docs/README.md) for workflows, state, budget and model routing.

## Design Decisions

The main design choices are recorded as [architecture decision records](https://github.com/JoaoVictorVM/jotta/blob/main/docs/decisions/README.md):

- [0001](https://github.com/JoaoVictorVM/jotta/blob/main/docs/decisions/0001-json-as-source-of-truth.md): run state lives in JSON files, and Markdown is only a view for people.
- [0002](https://github.com/JoaoVictorVM/jotta/blob/main/docs/decisions/0002-lean-as-default-profile.md): `lean` is the autonomous default, and high-risk work is elevated to `strict`.
- [0003](https://github.com/JoaoVictorVM/jotta/blob/main/docs/decisions/0003-no-langgraph-redis-vector-memory.md): no LangChain, LangGraph, Redis, mem0 or RAG in a harness around existing agents.
- [0004](https://github.com/JoaoVictorVM/jotta/blob/main/docs/decisions/0004-merge-commit-strategy.md): pull requests merge with a merge commit, never squash or rebase.

## Requirements

| Tool | When it is needed |
|---|---|
| Python 3.10+ | The `jotta` package and command. |
| Compatible coding agent | An agent that reads `AGENTS.md` or `CLAUDE.md`. |
| Git | GitHub workflows. |
| Orca CLI | Managed worktrees and visible agent sessions. |

Local use works without Git or Orca. Autonomous GitHub execution blocks when Orca is unavailable.

<a id="install"></a>

## Install

Install the package, then install the harness into the project where you want to use it:

```bash
python -m pip install git+https://github.com/JoaoVictorVM/jotta.git
cd /path/to/project
jotta install
jotta doctor
```

The workflows and skills copied into the project call the `jotta` command, so install the package in the Python environment you use in that project.

In Claude Code you can install the [plugin](https://github.com/JoaoVictorVM/jotta/blob/main/docs/concepts/claude-code.md#plugin) instead: `/plugin marketplace add JoaoVictorVM/jotta`, `/plugin install jotta@jotta`, and `/jotta:setup` in each project. In Codex, the [plugin](https://github.com/JoaoVictorVM/jotta/blob/main/docs/concepts/codex.md#plugin) installs with `codex plugin marketplace add JoaoVictorVM/jotta` and `codex plugin add jotta@jotta`, and the `jotta:setup` skill prepares each project.

`jotta install` copies `.jotta/`, `.planning/`, `AGENTS.md` and `CLAUDE.md`, fills the quality profiles from the detected stack, generates the Claude Code, Codex and OpenCode configuration under `.claude/`, `.codex/`, `.agents/` and `.opencode/`, creates the local planning and runtime folders and adds the harness files to the project's `.git/info/exclude`, so they stay out of commits. It never overwrites a file silently.

| Option | Effect |
|---|---|
| `--target <dir>` | Install into another directory instead of the current one. |
| `--dry-run` | Show the files, folders and Git exclusions without writing anything. |
| `--force-overwrite` | Replace existing harness files after confirmation. Add `--yes` to skip the question. |
| `--no-git-exclude` | Keep `.git/info/exclude` untouched, for projects that version the harness. |
| `--mcp <name>` | Add an optional MCP server to `.mcp.json`: `docs`, `github`, `browser` or `all`; repeatable. Without it, `install` asks about each one on a terminal. See [MCP servers](https://github.com/JoaoVictorVM/jotta/blob/main/docs/concepts/mcp.md). |
| `--no-mcp` | Add no MCP server and do not ask. |
| `--claude-plugin` | Leave the Claude Code hooks, agents and skills to the [plugin](https://github.com/JoaoVictorVM/jotta/blob/main/docs/concepts/claude-code.md#plugin) and write only the permission rules to `.claude/`. |
| `--codex-plugin` | Leave the Codex hooks and skills to the [plugin](https://github.com/JoaoVictorVM/jotta/blob/main/docs/concepts/codex.md#plugin) and keep the rules, agents and sandbox settings in `.codex/`. |

For unattended runs, `jotta devcontainer init` writes a [reference container](https://github.com/JoaoVictorVM/jotta/blob/main/docs/concepts/devcontainer.md) that mounts only the workspace, keeps host credentials and the Docker socket out and drops every capability.

<a id="getting-started"></a>

## Getting Started

1. Write your product requirements in `.planning/PRD.md` using `prd-writer`.
2. Check the validation commands that `jotta install` detected in `.jotta/sensors/computational/gates.json`, and fill any profile left empty.
3. Run `jotta doctor` from the consumer project.
4. Choose a prompt from `.jotta/prompts/` or ask your agent in natural language.

For example:

```text
Implement the product described in .planning/PRD.md using the lean profile,
autonomously, with delivery on GitHub.
```

You can also ask for smaller tasks:

```text
Classify and implement this bug locally.
Implement F03 using manual-classic.
Resume the recorded run.
Show harness status.
```

## Project Structure

```text
src/jotta/                   Python package and the jotta command
src/jotta/templates/         Files installed into a project: .jotta/, .planning/, AGENTS.md and CLAUDE.md
tests/                       Unit, command and installation tests
scripts/repository_check.py  Public repository and package checks
scripts/doc_check.py         Checks that the docs cite only files, commands and flags that exist
scripts/build_plugin.py      Generates the Claude Code and Codex plugins in plugins/ and their marketplaces
scripts/release.py           Checks a release tag and prints its notes from CHANGELOG.md
docs/                        Concept guides, decision records, model assumptions and publishing guide
AGENTS.md                    Instructions for agents developing Jotta
CLAUDE.md                    Bridge to AGENTS.md
```

## Development

Install the package in editable mode with the development tools:

```bash
python -m pip install -e ".[dev]"
jotta --help
python -m pytest --cov
ruff check src tests scripts
ruff format --check src tests scripts
mypy
```

Run the repository checks from the Jotta source checkout:

```bash
python scripts/repository_check.py
python scripts/doc_check.py
python scripts/build_plugin.py --check
jotta --root src/jotta/templates doctor
jotta --root src/jotta/templates models validate
```

CI runs lint, type checking and the tests with coverage on Ubuntu and Windows with Python 3.10 and 3.12, on pushes and pull requests. See the [publishing guide](https://github.com/JoaoVictorVM/jotta/blob/main/docs/PUBLISHING.md) for repository setup and GitHub configuration.

## Security and Local Data

Keep consumer-project runtime files, real planning documents, credentials, logs and execution state out of the public repository. The source repository's `.gitignore` covers generated development artifacts.

Read [SECURITY.md](https://github.com/JoaoVictorVM/jotta/blob/main/SECURITY.md) to report a vulnerability.

<a id="contributing"></a>

## Contributing

Read [CONTRIBUTING.md](https://github.com/JoaoVictorVM/jotta/blob/main/CONTRIBUTING.md) for the development workflow. You can help with bug reports, documentation and improvements to the harness. Behavior changes should include or update a case in `src/jotta/templates/.jotta/evals/cases/`.

## License

Distributed under the **MIT License**. See [LICENSE](https://github.com/JoaoVictorVM/jotta/blob/main/LICENSE).

<p align="right"><a href="#readme-top">Back to top</a></p>
