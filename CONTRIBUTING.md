# Contributing

Obrigado por contribuir com o Jotta.

## Antes de alterar

- Abra uma issue para mudancas amplas de comportamento.
- Preserve o modo `manual-classic` quando alterar os caminhos lean ou strict.
- Nao inclua PRDs reais, logs, credenciais, caminhos pessoais ou estado de projetos consumidores.
- Nao adicione nomes de modelos que a plataforma instalada nao reconhece.
- Mantenha `AGENTS.md` como indice, nao como deposito de regras extensas.

## Validacao local

Execute:

```bash
python scripts/repository_check.py
python scripts/doc_check.py
python scripts/build_plugin.py --check
ruff check src tests scripts
ruff format --check src tests scripts
mypy
python -m pytest --cov
jotta --root src/jotta/templates doctor
jotta --root src/jotta/templates models validate
```

Skills novas ou alteradas precisam de frontmatter valido, descricao objetiva e referencias existentes. `scripts/doc_check.py`, que o CI roda, falha quando um Markdown versionado tem link relativo para arquivo inexistente, cita entre crases um caminho de `.jotta/`, `.planning/`, `src/`, `docs/`, `evals/`, `scripts/`, `tests/` ou `.github/` que nao existe, ou usa um comando, subcomando ou flag do `jotta` que o CLI nao tem. Nos arquivos do template, so `.jotta/` e `.planning/` sao conferidos, porque os outros caminhos sao do projeto do usuario. Mudancas de decisao precisam de um caso em `src/jotta/templates/.jotta/evals/cases/`.

Os plugins do Claude Code e do Codex em `plugins/` e os marketplaces em `.claude-plugin/` e `.agents/plugins/` sao gerados a partir dos templates. Depois de mudar um agent, uma skill ou os hooks, rode `python scripts/build_plugin.py`; o CI falha com `--check` quando o plugin versionado difere do gerado.

## Falhas observadas

Toda falha do harness observada num eval ou em uso real entra em `evals/failure-log.md`, mesmo quando a correcao e imediata. O log existe para que a mesma falha nao volte sem que um teste, um caso ou uma regra perceba.

1. **Registre:** adicione uma linha com o proximo ID (`FAIL-` e tres digitos), a data, a origem (`eval` com o caso ou dataset, ou `use` com o comando), o que aconteceu e a classe. Descreva o comportamento observado, nao a causa que voce supoe.
2. **Corrija com uma protecao:** a coluna Fix diz o que impede a falha de voltar. Pode ser uma regra no `AGENTS.md` ou num guide, uma alteracao de skill, um caso novo ou atualizado em `src/jotta/templates/.jotta/evals/cases/` ou uma mudanca no runtime com teste. Uma correcao sem protecao nao fecha a entrada.
3. **Reavalie:** depois da correcao, rode o caso, o teste ou o eval que mostrou a falha e preencha a coluna Re-evaluated com a data e o que passou.
4. **Ligue a protecao a falha:** uma regra ou passo de skill criado por causa de uma falha termina com o ID entre parenteses, como `(FAIL-004)`. Um caso cita os IDs no front matter, como `failures: FAIL-004, FAIL-005`. O commit e o PR da correcao citam o ID.

`scripts/repository_check.py` falha quando um arquivo cita um ID que nao esta no log ou quando o log repete um ID. As regras escritas antes do log nao tem origem registrada; quando uma delas mudar por causa de uma falha, ela passa a citar o ID.

O `failure-log.md` do template comeca vazio e e de cada projeto instalado, para as falhas que o projeto observar. As falhas do proprio Jotta ficam no log do repositorio.

## Pull requests

Explique:

- O problema resolvido.
- O comportamento anterior e o novo.
- O impacto nos perfis `manual-classic`, `lean` e `strict`.
- As verificacoes executadas.
- O efeito esperado no consumo de contexto.
- O ID da falha do `evals/failure-log.md`, quando o PR corrige uma.

Nao inclua saidas completas de agentes ou logs longos. Use recibos compactos e exemplos sanitizados.
