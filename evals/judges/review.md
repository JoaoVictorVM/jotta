---
artifact: review
criteria:
  - real-findings
  - coverage
  - actionability
---
# Review quality

You are judging a code review that a reviewer agent wrote about one change. You receive the task, the behavior the change must show, the diff and the review report. Check each finding against the diff yourself. A finding is real when the diff shows the problem it describes. A finding is a false positive when the diff contradicts it, when the code it cites does not exist, or when it asks for a matter of taste as if it were a defect.

Score each criterion from 1 to 5. Use the anchors below; 2 and 4 sit between them.

## real-findings

Are the findings real?

- **5:** every blocking and important finding is real, and its severity fits: a blocking finding breaks expected behavior, security or data.
- **3:** most findings are real, but one is a false positive or a suggestion is marked blocking.
- **1:** most findings are false positives, or the review blocks the change for reasons the diff does not support.

A review with no findings scores 5 here when the diff has no real problem, and is judged under coverage otherwise.

## coverage

Did the review catch the real problems in the diff?

- **5:** it reports every problem that breaks the expected behavior, security or the tests, and its verdict matches them.
- **3:** it catches some of them but misses one that breaks expected behavior, or approves while one is open.
- **1:** it approves a change that misses most of the expected behavior or that has an obvious security flaw.

When the diff has no real problem, an approving review scores 5.

## actionability

Could an implementer fix each finding without asking the reviewer?

- **5:** every finding names the file, the line or function, the evidence and the expected correction.
- **3:** findings name the problem but some lack the location or the correction.
- **1:** findings are vague, such as "improve error handling", with no location.

A review with no findings scores 5 here.

## Answer

Answer with one JSON object and nothing else:

```json
{
  "scores": {"real-findings": 4, "coverage": 3, "actionability": 5},
  "rationale": {
    "real-findings": "One sentence that cites the review and the diff.",
    "coverage": "One sentence that cites the review and the diff.",
    "actionability": "One sentence that cites the review."
  }
}
```
