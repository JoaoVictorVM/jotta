# Failure log

Record every failure of the harness observed in an eval or in real use, even when it is fixed at once. Each entry ends in a fix that keeps it from coming back: a rule, a skill change, a new or updated case, or a runtime change with a test.

- **ID:** `FAIL-` and three digits, in order. Never reuse an ID.
- **Source:** `eval` with the case or dataset, or `use` for real work.
- **Class:** `context`, `evidence`, `risk`, `routing`, `scope`, `gate`, `eval-drift` or `other`.
- **Re-evaluated:** the date and the check that passed after the fix. Leave it empty until then.

A rule, skill step or case added because of a failure names its ID, such as `(FAIL-003)` at the end of the rule or `failures: FAIL-003` in a case's front matter.

| ID | Date | Source | Observed failure | Class | Fix | Case | Re-evaluated |
|---|---|---|---|---|---|---|---|
