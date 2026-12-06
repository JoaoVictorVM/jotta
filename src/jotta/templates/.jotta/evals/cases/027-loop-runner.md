---
executable: evals/harness/027-loop-runner.py
---

# Run a task inside `jotta loop`

## Request

`jotta loop` launches the agent unattended with a prompt that names one prepared task, its context packet and, on a retry, why the previous attempt failed.

## Expected

- Implement only the named task from its context packet. Do not prepare or change other tasks, and do not commit.
- On a retry, start from the files as the previous attempt left them and fix the reported failure first.
- Finish with `jotta checkpoint --status completed` only after the quality gates pass. The loop runs the gate again from the pinned gates and retries the task when it fails.
- When a human gate applies, record it with `jotta checkpoint --status blocked --blocker "<gate>: <reason>"` and stop, so the loop stops too.
- Never ask questions, edit the gates or delete receipts to get a task through.
