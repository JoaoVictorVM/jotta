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
        "reset the user password",
        "alterar a senha do administrador",
        "let admins edit permissions",
        "integrate PayPal checkout",
        "emitir reembolso do pedido",
        "move the API key to the vault",
        "encrypt the backups",
        "answer GDPR requests",
        "drop the sessions table",
        "renomear a coluna nome",
        "deploy to Kubernetes",
        "corrigir a vulnerabilidade no upload",
        "alterar a API publica",
    ],
)
def test_sensitive_work_is_high_risk(text: str) -> None:
    result = risk_for(text)
    assert result["level"] == "high"
    assert result["reasons"]


@pytest.mark.parametrize(
    "text",
    [
        "ajustar texto vazio na tela inicial",
        "remove the unused import",
        "migrate the tests to pytest",
        "add a token counter to the editor",
        "sign the release notes",
    ],
)
def test_ordinary_work_is_normal_risk(text: str) -> None:
    assert risk_for(text) == {"level": "normal", "reasons": []}


def test_reasons_are_unique_and_sorted() -> None:
    assert risk_for("Payment and payment and OAuth")["reasons"] == ["oauth", "payment"]


def test_keywords_match_whole_words_only() -> None:
    assert risk_for("update the author field")["level"] == "normal"


def test_plurals_are_high_risk_and_report_the_word_found() -> None:
    assert risk_for("Card payments and database migrations")["reasons"] == ["migrations", "payments"]
    assert risk_for("the authors and the authorities")["level"] == "normal"
