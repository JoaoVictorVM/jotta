from __future__ import annotations

import pytest

from jotta.core.risk import risk_for


@pytest.mark.parametrize(
    "text",
    [
        "change the OAuth login flow",
        "alterar autenticacao, pagamentos e migracao destrutiva",
        "add a breaking change to the public API",
        "store dados pessoais",
        "add card payments",
        "pagamentos com cartao",
        "rotate the secrets",
    ],
)
def test_sensitive_work_is_high_risk(text: str) -> None:
    result = risk_for(text)
    assert result["level"] == "high"
    assert result["reasons"]


def test_ordinary_work_is_normal_risk() -> None:
    assert risk_for("ajustar texto vazio na tela inicial") == {"level": "normal", "reasons": []}


def test_reasons_are_unique_and_sorted() -> None:
    assert risk_for("Payment and payment and OAuth")["reasons"] == ["oauth", "payment"]


def test_keywords_match_whole_words_only() -> None:
    assert risk_for("update the author field")["level"] == "normal"


def test_plurals_are_high_risk_and_report_the_word_found() -> None:
    assert risk_for("Card payments and database migrations")["reasons"] == ["migrations", "payments"]
    assert risk_for("the authors and the authorities")["level"] == "normal"
