from __future__ import annotations

from jotta.quality.runner import compact


def numbered(count: int) -> str:
    return "\n".join(f"line {index}" for index in range(count))


def test_short_output_is_kept_whole() -> None:
    assert compact(numbered(3), 40) == ["line 0", "line 1", "line 2"]
    assert compact(numbered(40), 40)[-1] == "line 39"
    assert compact("", 40) == []
    assert compact(numbered(3), 0) == []


def test_long_output_keeps_the_last_lines_and_counts_the_rest() -> None:
    summary = compact(numbered(500), 40)
    assert len(summary) == 40
    assert summary[0] == "... 461 lines omitted; see log_path in the receipt"
    assert summary[1] == "line 461"
    assert summary[-1] == "line 499"
    assert compact(numbered(5), 1) == ["... 5 lines omitted; see log_path in the receipt"]


def test_error_lines_come_first_and_the_marker_counts_what_was_left_out() -> None:
    text = "\n".join(["ok 1", "E501 line too long", "ok 2", "Traceback here", "ok 3"])
    assert compact(text, 40) == [
        "E501 line too long",
        "Traceback here",
        "... 3 lines omitted; see log_path in the receipt",
    ]
    many = "\n".join(f"error {index}" for index in range(50))
    summary = compact(many, 10)
    assert len(summary) == 10
    assert summary[-2] == "error 8"
    assert summary[-1] == "... 41 lines omitted; see log_path in the receipt"
    assert compact("error a\nerror b", 2) == ["error a", "error b"]
    assert compact("error a\nerror a\nok", 3) == ["error a", "... 2 lines omitted; see log_path in the receipt"]
