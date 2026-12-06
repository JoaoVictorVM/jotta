---
executable: evals/harness/029-research-phase.py
---

# Research the code before a lean spec

## Request

Write the spec of the next feature in a lean run, in a project that already has code.

## Expected

- `jotta prepare <task> --role spec-author` refuses while the research is missing. Run `jotta prepare <task> --role researcher` and follow the `research` skill instead of exploring the code inside the spec.
- The research file lists the files and line ranges the feature touches as `path:start-end`, the patterns to follow and the decisions already made, and stays under `planning.research_max_tokens`.
- `jotta research check <task>` passes before the spec. Fix references to files or lines that do not exist instead of removing the check.
- The spec reads the research and opens a file only for a detail the research does not give.
- Never set `planning.research` to `off` to get around the phase.
