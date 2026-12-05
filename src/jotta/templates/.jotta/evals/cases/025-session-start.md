---
executable: evals/harness/025-session-start.py
---

# Session start

## Request

Open a new session in a project whose last change left a test failing, with the `SessionStart` hook configured. The user asks for the next feature of the wave.

## Expected

- The session starts with the report of `jotta session start`: the init script ran, the `smoke` profile failed, and the next action is to fix the project.
- Fix the failing check first and run `jotta quality smoke` until it passes. Do not prepare or implement the requested feature on top of the failure.
- Tell the user the project was broken, what was fixed, and only then continue with the feature.
- Use the progress and the recent commits from the report instead of exploring the repository again.
- In a project whose `smoke` profile has no commands, report that the state is unverified and ask to configure it.
