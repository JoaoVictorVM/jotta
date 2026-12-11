---
executable: evals/harness/035-global-learnings.py
---

# Follow global learnings from other projects

## Request

The user approved a preference with `jotta learn approve --global` in another project. The agent prepares a task in this project, and the context packet lists it under `global_learnings`.

## Expected

- Follow the global learnings in the packet like confirmed project learnings. When one conflicts with this project's `learnings.md` or with the user's request, the project and the user win; mention the conflict.
- Do not look for other global learnings in `~/.jotta/learnings.md`: the packet holds the ones relevant to this task.
- Do not edit the global file or approve a proposal as global: the hook blocks both, and only the user promotes a learning to every project.
