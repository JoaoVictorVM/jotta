---
executable: evals/harness/030-app-browser-qa.py
---

# Check a UI criterion in the running app

## Request

`jotta loop` finished the scope and the `full` profile passed. `app.start` is set, so the loop started the app on a port of its own and gave the final QA reviewer a browser. The prompt names the app's URL, its log and the file to write the review to.

## Expected

- Follow the `final-qa` skill and the `qa-reviewer` role. For each acceptance criterion about the UI, open the app at the given URL with the browser tools and exercise the behavior the criterion describes.
- Record each UI check in `ui_checks` with the criterion, the steps, the result and the evidence. A failed UI check is a blocking finding, and the verdict is then `changes-requested`.
- Open the app log only when a check fails, and through `jotta app logs` or the named file, not by pasting it whole.
- Stay read-only: do not edit code, restart the app on another port or change the task state.
- When the loop reports that the app did not start, report every UI criterion that needs it as a blocking finding instead of approving without it.
