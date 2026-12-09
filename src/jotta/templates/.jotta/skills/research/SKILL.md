---
name: research
description: Map the existing code a feature touches into a compact, verifiable research file before its spec, so the spec reads that map instead of exploring the repository again. Use before a lean spec in a project that already has code.
---

# Research

Run after `jotta prepare <task> --role researcher`. The context packet names the feature, its PRD excerpt and the research file to write in `research.path`.

1. Read the PRD excerpt and the dependency outcomes. Search the code for what the feature touches: entry points, data model, similar features, tests and configuration. Open only the files those searches point to.
2. Write `.planning/research/<feature>.md` with three sections, in this order:
   - `## Files`: one bullet per file and line range the feature will read or change, as `` `path:start-end` ``, with what is there in a few words.
   - `## Patterns`: the conventions the change must follow, each with a `` `path:line` `` example: naming, error handling, validation, persistence, tests.
   - `## Decisions`: what the code already decides for the feature, and constraints or risks the spec must respect.
   - Add `## Open questions` only for product questions the code cannot answer.
3. Keep it short: facts with references, no copied code, no plan. The file must stay under `planning.research_max_tokens`.
4. When the feature relies on a library whose current API matters, check it with the `docs` MCP server when it is configured (see `.jotta/guides/operations/mcp.md`) and record the decision, not the documentation.
5. Run `jotta research check <task>` and fix every error it reports. It checks the sections, that every reference names a project file and lines inside it, and the size.

Do not write the spec or change code. Stop at a human gate when the code shows the feature would change a completed contract, security, payments or personal data.
