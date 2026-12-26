from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "evals" / "experiments" / "memory_retrieval.py"
SPEC = importlib.util.spec_from_file_location("memory_retrieval", SCRIPT)
assert SPEC and SPEC.loader
experiment = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(experiment)
DATA = json.loads(experiment.DATASET.read_text(encoding="utf-8"))


def test_every_label_names_a_learning() -> None:
    known = [item["id"] for item in DATA["learnings"]]
    tasks = [item["id"] for item in DATA["tasks"]]
    assert len(known) == len(set(known)) and len(tasks) == len(set(tasks))
    assert {name for task in DATA["tasks"] for name in task["relevant"]} <= set(known)


def test_measure_counts_right_wrong_and_missed_picks() -> None:
    data = {
        "learnings": [{"id": "a", "learning": "x" * 40}, {"id": "b", "learning": "y" * 80}],
        "tasks": [
            {"id": "t1", "group": "one", "relevant": ["a"], "text": "both"},
            {"id": "t2", "group": "two", "relevant": ["b"], "text": "none"},
        ],
    }
    row = experiment.measure("fake", lambda text: ["a", "b"] if text == "both" else [], data)
    assert (row["precision"], row["recall"], row["f1"], row["tokens_per_task"]) == (0.5, 0.5, 0.5, 15)
    assert row["groups"]["one"] == {"found": 1, "relevant": 1, "wrong": 1}
    assert row["misses"] == ["t2: b"]


def test_the_published_scores_of_jotta_are_current(tmp_path: Path) -> None:
    [published] = sorted(SCRIPT.parents[1].glob("results/*-memory-retrieval/results.json"))[-1:]
    expected = json.loads(published.read_text(encoding="utf-8"))["results"][0]
    row = experiment.measure("jotta", experiment.jotta(DATA["learnings"], tmp_path), DATA)
    for score in ("precision", "recall", "f1", "groups"):
        assert row[score] == expected[score]
