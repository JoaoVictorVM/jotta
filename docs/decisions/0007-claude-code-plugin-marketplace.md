# 0007: Distribute a Claude Code plugin from a marketplace in this repository

- Status: Accepted
- Date: 2026-12-12

## Context

Until now Jotta reached Claude Code only through `jotta install`, which copies the harness into a project and writes the hooks, agents and skills to the project's `.claude/` folder. Claude Code also installs plugins from marketplaces: a repository with `.claude-plugin/marketplace.json` that lists plugins with their hooks, agents, skills and commands. A plugin is updated in one place and offered with `/plugin`, where Claude Code users already look.

The plan had treated marketplace distribution as out of scope, because the runtime is the `jotta` CLI and the harness lives in each project. A plugin cannot install a Python package or copy files into a project, so it cannot replace either one.

## Decision

The repository is the marketplace. `.claude-plugin/marketplace.json` lists one plugin, `plugins/claude-code/`, which `scripts/build_plugin.py` generates from the harness templates and the Claude Code adapter. CI fails when the committed plugin differs from what the script generates.

The plugin carries only the wiring:

- hooks that run `jotta hook <event> --plugin`;
- the agents of `.jotta/agents/`;
- skill entries that send the agent to the project's `.jotta/skills/`;
- the commands `/jotta:setup`, `/jotta:doctor` and `/jotta:status`.

The CLI stays the runtime, and the harness stays in the project. `/jotta:setup` runs `jotta install --claude-plugin`, which sets `adapters.claude: plugin` in `.jotta/config.yaml`. In that mode the project's `.claude/` keeps only the permission rules, which a plugin cannot set, and the plugin's hooks answer. In any other project they return without output, so a user-wide plugin never acts outside a Jotta project and never runs next to the hooks of `jotta adapter claude`.

## Alternatives

- **Keep only `jotta install`.** It works, but every update needs `jotta adapter claude` in each project, and Claude Code users do not find Jotta through `/plugin`.
- **Submit the plugin to the official marketplace now.** The plugin still requires the CLI, which is not on PyPI yet, and the official catalog reviews each version. Our own marketplace ships first. The official one can list the same folder later.
- **Copy the full skills and workflows into the plugin.** The skills link to workflows, policies and runtime state in `.jotta/`. A second copy in the plugin would drift from the project's harness and the version the CLI expects.
- **Run the plugin hooks in every project.** The guard would then block commands in projects that never chose Jotta.

## Consequences

- Claude Code users install Jotta with `/plugin marketplace add JoaoVictorVM/jotta` and `/plugin install jotta@jotta`, then `/jotta:setup` in each project.
- A change to an agent, a skill or a hook needs `python scripts/build_plugin.py`, and CI enforces it.
- The project chooses between two modes, `project` and `plugin`. `jotta adapter claude --mode` switches between them and removes the generated files the other mode would duplicate.
- The plugin version follows the package version. When the CLI and the plugin drift, `jotta doctor` is the check.

Revisit this decision when the CLI is published on PyPI, which would allow a submission to the official marketplace, or when plugins can set permission rules, which would let plugin mode drop `.claude/` entirely.
