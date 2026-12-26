# 0008: Keep the file memory after measuring it against mem0

- Status: Accepted
- Date: 2026-12-26

## Context

[ADR 0003](./0003-no-langgraph-redis-vector-memory.md) rejected mem0 by argument and asked to revisit the decision if evals showed that exact search misses context that retrieval would find. This experiment measures that part: which learnings reach the context of a task.

`evals/datasets/memory-retrieval.json` holds 20 learnings and 32 tasks, each labeled with the learnings that apply. Eight tasks use a tag of the learning, eight describe the same need in other words, eight are in Portuguese and eight need no learning, some with a tag word in another sense. `evals/experiments/memory_retrieval.py` gives the same text to `relevant_global`, which matches tags as words, and to mem0 2.2.1 with local embeddings and `infer=False`, so no LLM runs. The [results](../../evals/results/2026-12-26-memory-retrieval/results.md) in short:

| Method | Precision | Recall | F1 | Tokens per task |
|---|---|---|---|---|
| Jotta | 69% | 42% | 0.52 | 8 |
| Every learning, no filter | 4% | 100% | 0.08 | 340 |
| mem0, MiniLM, default threshold | 9% | 96% | 0.17 | 152 |
| mem0, MiniLM, top 3 | 23% | 85% | 0.36 | 53 |
| mem0, mpnet, best threshold on this dataset | 72% | 50% | 0.59 | 10 |

The signal of ADR 0003 did appear. Jotta found all 10 learnings of the tasks that use a tag, but only 1 of the 16 of the tasks that say it in other words or in Portuguese. mem0 found most of those 16, at the price of many wrong picks: at its default threshold it returned 52 to 76 learnings for the eight tasks that need none, where Jotta returned 5.

## Decision

Jotta keeps the curated Markdown files and tag matching, and does not adopt mem0, not even as an optional integration.

- The gain does not hold up. Only the larger model at a threshold chosen on this same dataset beat the F1 of Jotta, 0.59 against 0.52, and it lost half of the learnings that tags find.
- The cost is high for a list this small. The mem0 environment had 79 packages and 396 MB, plus a 241 MB or 1,075 MB embedding model, against a runtime with no dependencies. Injecting all 20 learnings would cost 340 tokens.
- The misses have a cheaper remedy: tags that cover the synonyms and the languages the person writes tasks in.

## Alternatives

- **mem0 as an optional backend.** Keeps the runtime free of dependencies, but adds a second behavior to test and support for a gain this experiment does not show.
- **Drop the filter and inject every learning.** Never misses one and is cheap while the list is short. It gives the agent about 24 irrelevant instructions for each relevant one and grows with the list, which `jotta prepare` caps at ten.
- **Run the eval matrix with and without mem0.** It would measure success and cost, but each case is a single task in a new project and none depends on an earlier learning, so the difference would be noise.

## Consequences

- Recall depends on the tags a person chooses. The [learnings guide](../concepts/learnings.md#global-learnings) says how to choose them.
- The experiment exposed two defects in the matching, both fixed: a tag before a full stop and a tag with an accent never matched.
- The evidence has limits. The dataset is small and was written by the author of the experiment, its learnings are in English, and nothing here measures the effect on the agent's success or the facts mem0 extracts with an LLM.

Revisit this decision when a person has more global learnings than fit in the packet, or when real tasks keep missing learnings whose tags already cover synonyms and languages. An experiment that changes it should use tasks from real projects.
