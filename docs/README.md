# Documentation

## Concepts

- [Architecture](./concepts/architecture.md): the package, the installed harness and the principles behind them.
- [Workflows](./concepts/workflows.md): how product, change and quality requests are handled, and the research that comes before a lean spec in a project with code.
- [Profiles](./concepts/profiles.md): `manual-classic`, `lean` and `strict`, and when each one applies.
- [Guides and sensors](./concepts/guides-and-sensors.md): what steers the agent before it acts and what checks it afterwards.
- [State machine](./concepts/state-machine.md): runtime files, run and task states, and evidence.
- [Budget and routing](./concepts/budget-and-routing.md): budget gates, context targets per stage and model selection.
- [OpenTelemetry export](./concepts/opentelemetry.md): a run's measured usage as a trace, with Langfuse and Claude Code setup.
- [Loop](./concepts/loop.md): `jotta loop`, which works through the ready tasks of a wave with one fresh agent process per attempt, checks the finished wave and stops on gates, budget and limits.
- [App and browser QA](./concepts/app.md): `jotta app`, which serves each checkout on its own port with compact logs, and the final QA that checks UI criteria in the running app.
- [Reference devcontainer](./concepts/devcontainer.md): the container for autonomous runs, its trust model and the restricted network.
- [MCP servers](./concepts/mcp.md): the optional library docs, GitHub and browser servers that `jotta install` and `jotta mcp add` write to `.mcp.json`, and when agents use each one.
- [Learnings](./concepts/learnings.md): the learning proposals Jotta drafts from hook blocks, failures, retries and corrections, and the approval that writes them to `learnings.md` or, for every project, to `~/.jotta/learnings.md`.
- [Hooks](./concepts/hooks.md): the checks that run before each tool call and block forbidden actions.
- [Claude Code adapter](./concepts/claude-code.md): the settings, subagents and skills generated under `.claude/`.
- [Codex adapter](./concepts/codex.md): the hooks, config, agents and skills generated for Codex, and the parity with Claude Code.
- [OpenCode adapter](./concepts/opencode.md): the permission rules, subagents and skills generated for OpenCode, and what it does not enforce.
- [Model assumptions](./model-assumptions.md): why each mechanism exists and when to revisit it.

## Design decisions

- [Decision records](./decisions/README.md): why run state is JSON, why `lean` is the default, why there is no orchestration framework or vector memory, and why pull requests use merge commits.

## Project

- [Publishing](./PUBLISHING.md)
