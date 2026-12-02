"""Keyword-based risk classification for task descriptions.

Each keyword also matches its plural with ``s``. The vocabulary is measured against
``evals/datasets/risk-classifier.jsonl`` with ``jotta eval risk``; ADR 0006 explains why it stays a keyword list.
"""

from __future__ import annotations

import re

from jotta.core.state import JSONDict

KEYWORDS = (
    # Authentication.
    r"auth",
    r"authentication",
    r"autenticacao",
    r"autenticação",
    r"login",
    r"oauth",
    r"sso",
    r"sign[- ]?in",
    r"password",
    r"senha",
    r"two-factor",
    r"2fa",
    r"mfa",
    r"dois fatores",
    r"jwt",
    r"session cookie",
    r"magic link",
    # Authorization.
    r"authorization",
    r"autorizacao",
    r"autorização",
    r"permission",
    r"permissao",
    r"permissão",
    r"permissoes",
    r"permissões",
    r"access control",
    r"controle de acesso",
    r"rbac",
    r"role-based",
    r"privilege",
    # Payments.
    r"payment",
    r"pagamento",
    r"billing",
    r"faturamento",
    r"cobranca",
    r"cobrança",
    r"refund",
    r"reembolso",
    r"estorno",
    r"checkout",
    r"invoice",
    r"subscription",
    r"stripe",
    r"paypal",
    r"mercado pago",
    r"pix",
    # Secrets and encryption.
    r"secret",
    r"segredo",
    r"credential",
    r"credencial",
    r"credenciais",
    r"api key",
    r"chave de api",
    r"api token",
    r"access token",
    r"tokens? de acesso",
    r"private key",
    r"chave privada",
    r"encrypt(?:ed|ion)?",
    r"decrypt(?:ed|ion)?",
    r"criptografia",
    r"criptografar",
    # Personal data.
    r"personal data",
    r"dados pessoais",
    r"personal information",
    r"pii",
    r"gdpr",
    r"lgpd",
    r"cpf",
    r"tax id",
    r"delete (?:a |the )?(?:user's )?account",
    r"exclu(?:ir|são|sao) (?:d?a )?conta",
    # Data migrations.
    r"migration",
    r"migracao",
    r"migração",
    r"backfill",
    r"(?:drop|rename|remove|delete|renomear|remover|apagar|excluir) "
    r"(?:the |a |o )?(?:\w+ ){0,2}(?:table|column|tabela|coluna)",
    # Infrastructure.
    r"production",
    r"produção",
    r"producao",
    r"infrastructure",
    r"infraestrutura",
    r"deploy",
    r"deployment",
    r"terraform",
    r"kubernetes",
    r"load balancer",
    r"balanceador de carga",
    # Security.
    r"security",
    r"segurança",
    r"seguranca",
    r"vulnerability",
    r"vulnerabilities",
    r"vulnerabilidade",
    r"sql injection",
    r"injeção de sql",
    r"injecao de sql",
    r"xss",
    r"csrf",
    r"cors",
    r"sanitize",
    # Public interfaces.
    r"public api",
    r"api pública",
    r"api publica",
    r"breaking change",
)

HIGH_RISK = re.compile(r"(?i)\b(" + "|".join(KEYWORDS) + r")s?\b")


def risk_for(text: str) -> JSONDict:
    reasons = sorted({match.group(0).lower() for match in HIGH_RISK.finditer(text)})
    return {"level": "high" if reasons else "normal", "reasons": reasons}
