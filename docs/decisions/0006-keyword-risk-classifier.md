# 0006: Keep the risk classifier as a measured keyword list

- Status: Accepted
- Date: 2026-12-02

## Context

`jotta prepare` classifies each task from its request, its PRD section and its spec. A high-risk task under the `lean` profile runs as `strict`, with the human gates that come with it. Missing a risky task removes those gates. Flagging a harmless one only adds review work.

Until now the classifier was a regular expression of about twenty keywords, and nothing measured it. `evals/datasets/risk-classifier.jsonl` now holds 136 task descriptions, half in English and half in Portuguese, labeled by hand. 70 are labeled high and 66 normal. A task is high risk when it changes:
- authentication or authorization;
- payments or billing;
- secrets or encryption;
- personal data;
- a data migration;
- production infrastructure;
- a security control;
- a public interface.

A task that only mentions one of these topics, such as a docs page about payments or the color of the login button, is normal. `jotta eval risk` scores the classifier on that file.

The original expression had a precision of 0.708 and a recall of 0.243. It missed 53 of the 70 risky tasks. Most of the misses were common words it lacked: password, senha, permissions in English, credentials, encryption in English, deploy, segurança, produção, refund, cobrança, XSS and CSRF.

## Decision

The classifier stays a keyword list in `jotta.core.risk`, grouped by topic, with the plural rule from before. The vocabulary was widened to cover the gaps the dataset showed. With the wider list, the classifier scores:

| Set | Tasks | Precision | Recall | F1 |
|---|---|---|---|---|
| All | 136 | 0.889 | 0.914 | 0.901 |
| English | 68 | 0.892 | 0.943 | 0.917 |
| Portuguese | 68 | 0.886 | 0.886 | 0.886 |

The test suite fails if precision drops below 0.85 or recall below 0.9 on the dataset. A vocabulary change that lowers either number needs a new measurement here.

The scores were measured on the same dataset that guided the new keywords, so they overstate how the list does on unseen tasks. A misclassified task found in real use becomes a new row in the dataset.

## Alternatives

- **Keep the original expression.** Its recall of 0.243 means three in four risky tasks ran without the strict gates.
- **Ask a model to classify the task.** It would read intent, not words, and catch the six tasks the list still misses. Those tasks are about roles, data ownership, response formats that partners consume and a backfill described in Portuguese. But `jotta prepare` would need a network call, a credential and a cost on every task. It would also give a different answer from one run to the next. The runtime would no longer work offline, and the hooks could not repeat the decision.
- **Weight words by context**, for example ignore "login" next to "color" or "typo". That would fix four of the eight false alarms. Each rule would be a guess fitted to a few rows, and the list would be harder to read.

## Consequences

- The classification stays deterministic, offline and explainable: `reasons` names the words that matched.
- Tasks that only mention a sensitive topic, such as UI copy on the login page, run as `strict`. That costs extra review, not a missed gate.
- Risk that a description never names still passes as normal. Examples are a restriction by role without the word "permission", or a response format that partners consume. A person can still choose `strict` for those tasks.
- We revisit this decision if real use shows recall well below the measured 0.9, or if Jotta gains a model call in `prepare` for another reason. A model could then check the tasks that the list marks as normal.
