# Evals

Run these behavior cases after a structural change to the harness. Cases 001 to 011 preserve the original contracts. Cases 012 to 026 cover the v0.5 lean runtime, Orca lifecycle, compact quality evidence, profile routing, context discovery, final QA, the task edit scope, the quality receipt required to stop, the Claude Code subagents, the Codex hooks, the OpenCode permissions, the permissions per profile, the pinned quality gates, the session start and the green smoke that a new task requires.

Automated structural checks:

```bash
jotta doctor
jotta models validate
```

A case whose front matter names an `executable` file is also checked without an agent: the Jotta repository runs that file with `jotta eval harness`. It checks what Jotta enforces on its own:
- the commands and their state;
- the hooks' decisions;
- the settings generated for each agent.

The case's text still describes the agent's side, such as stopping to ask the user instead of working around a denial. A person reviews that part.

The cases without an `executable` file depend on an agent's judgment across providers, so a person runs them by hand.

A case's `failures` field names the failures of Jotta it guards, from the failure log of the Jotta repository. Record the failures of the harness you observe in this project in `failure-log.md`.
