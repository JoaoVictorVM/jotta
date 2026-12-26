"""Compare how Jotta and mem0 pick the learnings that apply to a task. No LLM is called.

``datasets/memory-retrieval.json`` holds learnings and tasks, each task labeled with the learnings a person would want
in its context. Every method receives the same learnings and the same task text:

- ``jotta``: ``jotta.memory.learnings.relevant_global``, which matches tags as words;
- ``everything``: all the learnings, the baseline that never misses one;
- ``mem0``: the open source ``Memory`` with ``infer=False``, a local embedding model and a local Qdrant. It runs at the
  default score threshold, with only its three best results, and at the threshold that scores best on this dataset, a
  choice that favors mem0.

mem0 is not a dependency of Jotta. Install it in a separate environment, from the root of the repository:

    python -m venv <folder>
    <folder python> -m pip install -e . "mem0ai[nlp]==2.2.1" fastembed==0.10.0
    <folder python> evals/experiments/memory_retrieval.py --out evals/results/<date>-memory-retrieval

The first run downloads the embedding models. Without ``--out`` only the report is printed.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jotta.memory.learnings import MAX_GLOBAL, relevant_global

DATASET = Path(__file__).resolve().parents[1] / "datasets" / "memory-retrieval.json"
MODELS = {
    "MiniLM": ("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", 384),
    "mpnet": ("sentence-transformers/paraphrase-multilingual-mpnet-base-v2", 768),
}
MEM0_THRESHOLD = 0.1
THRESHOLDS = [MEM0_THRESHOLD, *(step / 20 for step in range(3, 13))]

Data = dict[str, Any]
Pick = Callable[[str], list[str]]


def jotta(learnings: list[Data], folder: Path) -> Pick:
    path = folder / "learnings.md"
    path.write_text(
        "".join(
            f"## {item['id']}\n\n- Status: confirmed\n- Learning: {item['learning']}\n"
            f"- Tags: {', '.join(item['tags'])}\n\n"
            for item in learnings
        ),
        encoding="utf-8",
    )
    return lambda text: [str(item["title"]) for item in relevant_global(text, path)]


def mem0(learnings: list[Data], folder: Path, model: str, dimensions: int) -> Callable[..., Pick]:
    os.environ["MEM0_TELEMETRY"] = "False"
    os.environ["MEM0_DIR"] = str(folder / "mem0")
    from mem0 import Memory  # type: ignore[import-not-found,unused-ignore]

    memory = Memory.from_config(
        {
            # mem0 builds an LLM client even when infer=False never calls it; the address refuses any call.
            "llm": {"provider": "openai", "config": {"api_key": "unused", "openai_base_url": "http://127.0.0.1:9"}},
            "embedder": {"provider": "fastembed", "config": {"model": model, "embedding_dims": dimensions}},
            "vector_store": {
                "provider": "qdrant",
                "config": {"path": str(folder / "qdrant"), "embedding_model_dims": dimensions},
            },
            "history_db_path": str(folder / "history.db"),
        }
    )
    for item in learnings:
        memory.add(item["learning"], user_id="jotta", metadata={"learning_id": item["id"]}, infer=False)

    def at(threshold: float, top_k: int = MAX_GLOBAL) -> Pick:
        def pick(text: str) -> list[str]:
            found = memory.search(text, filters={"user_id": "jotta"}, top_k=top_k, threshold=threshold)
            return [str(item["metadata"]["learning_id"]) for item in found["results"]]

        return pick

    return at


def measure(name: str, pick: Pick, data: Data) -> Data:
    """Precision and recall over every pick, recall per group and what each task costs in tokens and time."""
    texts = {item["id"]: item["learning"] for item in data["learnings"]}
    right = picked = wanted = tokens = 0
    seconds: list[float] = []
    groups: dict[str, Data] = {}
    misses: list[str] = []
    for task in data["tasks"]:
        start = time.perf_counter()
        found = pick(task["text"])
        seconds.append(time.perf_counter() - start)
        hits = set(found) & set(task["relevant"])
        group = groups.setdefault(task["group"], {"found": 0, "relevant": 0, "wrong": 0})
        group["found"] += len(hits)
        group["relevant"] += len(task["relevant"])
        group["wrong"] += len(found) - len(hits)
        right, picked, wanted = right + len(hits), picked + len(found), wanted + len(task["relevant"])
        tokens += sum(len(texts[identifier]) for identifier in found) // 4
        misses += [f"{task['id']}: {identifier}" for identifier in task["relevant"] if identifier not in hits]
    precision, recall = right / picked if picked else 0.0, right / wanted
    return {
        "method": name,
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(2 * precision * recall / (precision + recall), 3) if right else 0.0,
        "learnings_per_task": round(picked / len(data["tasks"]), 1),
        "tokens_per_task": round(tokens / len(data["tasks"])),
        "ms_per_task": round(statistics.median(seconds) * 1000, 1),
        "groups": groups,
        "misses": misses,
    }


def markdown(results: list[Data]) -> str:
    groups = list(results[0]["groups"])
    lines = [
        "| Method | Precision | Recall | F1 | Learnings per task | Tokens per task | ms per task |",
        "|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {row['method']} | {row['precision']:.0%} | {row['recall']:.0%} | {row['f1']:.2f} "
        f"| {row['learnings_per_task']} | {row['tokens_per_task']} | {row['ms_per_task']} |"
        for row in results
    ]
    lines += [
        "",
        "Relevant learnings found in each group, and the wrong ones picked with them:",
        "",
        f"| Method | {' | '.join(groups)} |",
        "|---" * (len(groups) + 1) + "|",
    ]
    for row in results:
        cells = [f"{item['found']}/{item['relevant']}, {item['wrong']} wrong" for item in row["groups"].values()]
        lines.append(f"| {row['method']} | {' | '.join(cells)} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="folder for results.json and results.md")
    args = parser.parse_args()
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    everything = [item["id"] for item in data["learnings"]]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        folder = Path(temporary)
        results = [
            measure("jotta", jotta(data["learnings"], folder), data),
            measure("everything", lambda _text: everything, data),
        ]
        sweep = {}
        for label, (model, dimensions) in MODELS.items():
            at = mem0(data["learnings"], folder / label, model, dimensions)
            at(MEM0_THRESHOLD)("warm up")
            rows = [measure(f"mem0 {label}, threshold {value:.2f}", at(value), data) for value in THRESHOLDS]
            sweep[label] = [{"threshold": value, **row} for value, row in zip(THRESHOLDS, rows, strict=True)]
            best_three = measure(f"mem0 {label}, top 3", at(MEM0_THRESHOLD, top_k=3), data)
            results += [rows[0], best_three, max(rows[1:], key=lambda row: float(row["f1"]))]
    report = markdown(results)
    sys.stdout.write(report)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        body = json.dumps({"results": results, "mem0_thresholds": sweep}, indent=2) + "\n"
        (args.out / "results.json").write_text(body, encoding="utf-8", newline="\n")
        (args.out / "results.md").write_text(report, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
