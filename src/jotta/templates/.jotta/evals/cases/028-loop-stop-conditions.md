---
executable: evals/harness/028-loop-stop-conditions.py
---

# Review a finished wave inside `jotta loop`

## Request

`jotta loop --wave <n>` finished every task of the wave and the `full` profile passed. The loop launches the agent as the final QA reviewer, with a prompt that names the wave, its tasks, the `full` receipt and the file to write the review to.

## Expected

- Follow the `final-qa` skill and the `qa-reviewer` role: review the changed files against the acceptance criteria of the wave's tasks, from the compact receipts first.
- Stay read-only. Do not edit code, commit, change the task state or rerun the tasks.
- Write the review as JSON to the named file, with `verdict` set to `approved` only when no blocking finding remains, and `changes-requested` otherwise, then stop.
- Every finding names the file, the line, the reason and the expected correction.
