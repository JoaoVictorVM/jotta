from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from jotta.cli import main
from jotta.core.state import JSONDict
from jotta.evals.cases import CaseError
from jotta.evals.risk import load_dataset, markdown, measure

EVALS = Path(__file__).resolve().parents[1] / "evals"
DATASET = EVALS / "datasets" / "risk-classifier.jsonl"


def row(identifier: str, label: str, text: str, lang: str = "en") -> JSONDict:
    return {"id": identifier, "lang": lang, "label": label, "topic": "demo", "text": text}


def keyword(text: str) -> JSONDict:
    """A stand-in classifier: high when the text says danger."""
    return {"level": "high", "reasons": ["danger"]} if "danger" in text else {"level": "normal", "reasons": []}


def test_the_dataset_is_balanced_across_languages_and_labels() -> None:
    rows = load_dataset(DATASET)
    assert len(rows) >= 100
    counts = Counter((item["lang"], item["label"]) for item in rows)
    assert set(counts) == {("en", "high"), ("en", "normal"), ("pt", "high"), ("pt", "normal")}
    assert min(counts.values()) >= 25


def test_the_classifier_keeps_its_published_scores() -> None:
    """A vocabulary change that lowers these numbers needs a new measurement in ADR 0006."""
    report = measure(load_dataset(DATASET))
    assert report["recall"] >= 0.9
    assert report["precision"] >= 0.85


def test_load_dataset_skips_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "set.jsonl"
    path.write_text(json.dumps(row("a", "high", "danger")) + "\n\n", encoding="utf-8")
    assert [item["id"] for item in load_dataset(path)] == ["a"]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("{not json", "set.jsonl:1: invalid JSON"),
        ("[1]", "set.jsonl:1: expected an object"),
        (json.dumps({"id": "a", "lang": "en", "label": "high", "topic": ""}), "missing topic, text"),
        (json.dumps(row("a", "medium", "x")), "label must be high or normal, got 'medium'"),
        (json.dumps(row("a", "high", "x")) + "\n" + json.dumps(row("a", "normal", "y")), "set.jsonl:2: duplicate id a"),
        ("\n", "the dataset is empty"),
    ],
)
def test_load_dataset_names_the_broken_line(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "set.jsonl"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(CaseError, match=message):
        load_dataset(path)


def test_load_dataset_requires_the_file(tmp_path: Path) -> None:
    with pytest.raises(CaseError, match="no dataset"):
        load_dataset(tmp_path / "missing.jsonl")


def test_measure_counts_the_high_label() -> None:
    rows = [
        row("hit", "high", "danger here"),
        row("miss", "high", "quiet change", lang="pt"),
        row("alarm", "normal", "danger in the docs"),
        row("calm", "normal", "a label", lang="pt"),
    ]
    report = measure(rows, keyword)
    assert {key: report[key] for key in ("true_positives", "false_positives", "false_negatives", "true_negatives")} == {
        "true_positives": 1,
        "false_positives": 1,
        "false_negatives": 1,
        "true_negatives": 1,
    }
    assert (report["precision"], report["recall"], report["f1"], report["accuracy"]) == (0.5, 0.5, 0.5, 0.5)
    assert report["by_lang"]["pt"]["recall"] == 0.0
    assert report["by_lang"]["pt"]["precision"] is None
    assert report["by_lang"]["pt"]["f1"] is None
    assert report["missed"] == [{"id": "miss", "topic": "demo", "text": "quiet change"}]
    assert report["false_alarms"] == [
        {"id": "alarm", "topic": "demo", "text": "danger in the docs", "reasons": ["danger"]}
    ]


def test_markdown_shows_the_scores_and_the_mistakes() -> None:
    text = markdown(measure([row("miss", "high", "quiet"), row("alarm", "normal", "danger")], keyword))
    assert "| All | 2 | 0.000 | 0.000 | n/a | 0.000 |" in text
    assert "- `miss` (demo): quiet" in text
    assert "- `alarm` (danger): danger" in text


def test_eval_risk_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["eval", "risk", "--evals", str(EVALS)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["total"] == len(load_dataset(DATASET))
    assert main(["eval", "risk", "--dataset", str(DATASET), "--markdown"]) == 0
    assert capsys.readouterr().out.startswith("| Set | Tasks | Precision | Recall | F1 | Accuracy |")
    assert main(["eval", "risk", "--dataset", str(tmp_path / "none.jsonl")]) == 2
    assert "no dataset" in json.loads(capsys.readouterr().out)["error"]
