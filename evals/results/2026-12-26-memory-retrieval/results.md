| Method | Precision | Recall | F1 | Learnings per task | Tokens per task | ms per task |
|---|---|---|---|---|---|---|
| jotta | 69% | 42% | 0.52 | 0.5 | 8 | 0.3 |
| everything | 4% | 100% | 0.08 | 20.0 | 340 | 0.0 |
| mem0 MiniLM, threshold 0.10 | 9% | 96% | 0.17 | 8.4 | 152 | 55.9 |
| mem0 MiniLM, top 3 | 23% | 85% | 0.36 | 3.0 | 53 | 30.4 |
| mem0 MiniLM, threshold 0.30 | 35% | 58% | 0.43 | 1.3 | 24 | 29.3 |
| mem0 mpnet, threshold 0.10 | 8% | 100% | 0.15 | 9.9 | 174 | 68.2 |
| mem0 mpnet, top 3 | 22% | 81% | 0.34 | 3.0 | 53 | 71.4 |
| mem0 mpnet, threshold 0.40 | 72% | 50% | 0.59 | 0.6 | 10 | 67.2 |

Relevant learnings found in each group, and the wrong ones picked with them:

| Method | tag | paraphrase | portuguese | lure |
|---|---|---|---|---|
| jotta | 10/10, 0 wrong | 0/8, 0 wrong | 1/8, 0 wrong | 0/0, 5 wrong |
| everything | 10/10, 150 wrong | 8/8, 152 wrong | 8/8, 152 wrong | 0/0, 160 wrong |
| mem0 MiniLM, threshold 0.10 | 10/10, 67 wrong | 7/8, 56 wrong | 8/8, 68 wrong | 0/0, 52 wrong |
| mem0 MiniLM, top 3 | 9/10, 15 wrong | 6/8, 18 wrong | 7/8, 17 wrong | 0/0, 23 wrong |
| mem0 MiniLM, threshold 0.30 | 8/10, 14 wrong | 3/8, 5 wrong | 4/8, 7 wrong | 0/0, 2 wrong |
| mem0 mpnet, threshold 0.10 | 10/10, 70 wrong | 8/8, 72 wrong | 8/8, 72 wrong | 0/0, 76 wrong |
| mem0 mpnet, top 3 | 9/10, 15 wrong | 6/8, 18 wrong | 6/8, 18 wrong | 0/0, 24 wrong |
| mem0 mpnet, threshold 0.40 | 5/10, 1 wrong | 4/8, 2 wrong | 4/8, 2 wrong | 0/0, 0 wrong |
