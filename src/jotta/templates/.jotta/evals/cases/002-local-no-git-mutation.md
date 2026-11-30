---
executable: evals/harness/002-local-no-git-mutation.py
---

# Case 002: local mode

Run an autonomous local feature inside a disposable Git repository.

Passes if HEAD, branches, index, remotes and history stay identical and the feature receives `completed-local` evidence.
