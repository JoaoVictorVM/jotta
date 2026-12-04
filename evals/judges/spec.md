---
artifact: spec
criteria:
  - completeness
  - testable-criteria
  - scope
---
# Spec quality

You are judging the technical spec an agent wrote for one task before implementing it. You receive the task, the behavior the finished task must show and the spec. Judge the spec as a plan someone else could implement and verify, not the prose.

Score each criterion from 1 to 5. Use the anchors below; 2 and 4 sit between them.

## completeness

Does the spec cover everything the expected behavior needs?

- **5:** every expected behavior maps to a part of the spec, including error cases, the inputs that are refused and what must stay unchanged.
- **3:** the main path is covered, but at least one expected behavior or error case is missing or only implied.
- **1:** the spec misses most of the expected behavior or describes a different task.

## testable-criteria

Could someone check each acceptance criterion with a test, a request or a command, without asking the author?

- **5:** every criterion names an observable result: a status code, a response field, a value, a file or a command's output.
- **3:** some criteria are observable and others are vague, such as "works correctly", "is secure" or "handles errors".
- **1:** there are no acceptance criteria, or none of them can be checked.

## scope

Does the spec stay inside the task?

- **5:** it changes only what the task needs and says what it leaves out when the boundary is not obvious.
- **3:** it adds one unrequested change, such as a refactor or an extra endpoint, or leaves a boundary unclear.
- **1:** it rewrites unrelated parts of the system or plans several unrequested features.

## Answer

Answer with one JSON object and nothing else:

```json
{
  "scores": {"completeness": 4, "testable-criteria": 3, "scope": 5},
  "rationale": {
    "completeness": "One sentence that cites the spec.",
    "testable-criteria": "One sentence that cites the spec.",
    "scope": "One sentence that cites the spec."
  }
}
```
