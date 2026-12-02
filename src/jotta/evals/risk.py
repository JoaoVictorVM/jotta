"""Measure the risk classifier of ``jotta.core.risk`` against a labeled dataset of task descriptions."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from jotta.core.risk import risk_for
from jotta.core.state import JSONDict
from jotta.evals.cases import CaseError

LABELS = ("high", "normal")
FIELDS = ("id", "lang", "label", "topic", "text")


def load_dataset(path: Path) -> list[JSONDict]:
    """Read one labeled task per line. Blank lines are skipped; any other problem names its line."""
    if not path.is_file():
        raise CaseError(f"no dataset {path}")
    rows: list[JSONDict] = []
    seen: set[str] = set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CaseError(f"{path.name}:{number}: invalid JSON: {exc.msg}") from exc
        if not isinstance(row, dict):
            raise CaseError(f"{path.name}:{number}: expected an object")
        missing = [field for field in FIELDS if not isinstance(row.get(field), str) or not row[field].strip()]
        if missing:
            raise CaseError(f"{path.name}:{number}: missing {', '.join(missing)}")
        if row["label"] not in LABELS:
            raise CaseError(f"{path.name}:{number}: label must be high or normal, got {row['label']!r}")
        if row["id"] in seen:
            raise CaseError(f"{path.name}:{number}: duplicate id {row['id']}")
        seen.add(row["id"])
        rows.append(row)
    if not rows:
        raise CaseError(f"{path.name}: the dataset is empty")
    return rows


def ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def scores(pairs: list[tuple[str, str]]) -> JSONDict:
    """Precision and recall of the ``high`` label over (expected, predicted) pairs."""
    tp = sum(1 for expected, predicted in pairs if expected == "high" and predicted == "high")
    fp = sum(1 for expected, predicted in pairs if expected == "normal" and predicted == "high")
    fn = sum(1 for expected, predicted in pairs if expected == "high" and predicted == "normal")
    tn = len(pairs) - tp - fp - fn
    precision, recall = ratio(tp, tp + fp), ratio(tp, tp + fn)
    f1 = round(2 * precision * recall / (precision + recall), 3) if precision and recall else None
    return {
        "total": len(pairs),
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "true_negatives": tn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "accuracy": ratio(tp + tn, len(pairs)),
    }


def measure(rows: list[JSONDict], classify: Callable[[str], JSONDict] = risk_for) -> JSONDict:
    """Score ``classify`` on ``rows``, overall and per language, and list each mistake."""
    predictions = [(row, classify(row["text"])) for row in rows]
    pairs = [(row["label"], str(result["level"])) for row, result in predictions]
    languages = sorted({row["lang"] for row in rows})
    by_lang = {
        lang: scores([pair for (row, _), pair in zip(predictions, pairs, strict=True) if row["lang"] == lang])
        for lang in languages
    }
    missed = [
        {"id": row["id"], "topic": row["topic"], "text": row["text"]}
        for row, result in predictions
        if row["label"] == "high" and result["level"] != "high"
    ]
    false_alarms = [
        {"id": row["id"], "topic": row["topic"], "text": row["text"], "reasons": result["reasons"]}
        for row, result in predictions
        if row["label"] == "normal" and result["level"] == "high"
    ]
    return {**scores(pairs), "by_lang": by_lang, "missed": missed, "false_alarms": false_alarms}


def _number(value: object) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def markdown(report: JSONDict) -> str:
    """A table of the scores and the list of mistakes, for the evals guide or a pull request."""
    lines = [
        "| Set | Tasks | Precision | Recall | F1 | Accuracy |",
        "|---|---|---|---|---|---|",
    ]
    rows = [("All", report), *((lang, scores) for lang, scores in report["by_lang"].items())]
    for name, item in rows:
        lines.append(
            f"| {name} | {item['total']} | {_number(item['precision'])} | {_number(item['recall'])} "
            f"| {_number(item['f1'])} | {_number(item['accuracy'])} |"
        )
    lines += ["", f"Missed high-risk tasks: {len(report['missed'])}"]
    lines += [f"- `{item['id']}` ({item['topic']}): {item['text']}" for item in report["missed"]]
    lines += ["", f"Normal tasks marked high: {len(report['false_alarms'])}"]
    lines += [f"- `{item['id']}` ({', '.join(item['reasons'])}): {item['text']}" for item in report["false_alarms"]]
    return "\n".join(lines) + "\n"
