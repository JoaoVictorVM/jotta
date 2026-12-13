## Problema

Descreva o problema resolvido.

## Mudanca

Descreva o comportamento anterior e o novo.

## Perfis afetados

- [ ] manual-classic
- [ ] lean
- [ ] strict

## Validacao

- [ ] `python scripts/repository_check.py`, `python scripts/doc_check.py` e `python scripts/build_plugin.py --check`
- [ ] `jotta --root src/jotta/templates doctor`
- [ ] `ruff check src tests scripts` e `ruff format --check src tests scripts`
- [ ] `mypy`
- [ ] `python -m pytest --cov`
- [ ] Caso de avaliacao adicionado ou atualizado quando necessario

## Contexto e seguranca

- [ ] Nao inclui runtime, planejamento real, caminhos pessoais ou credenciais
- [ ] O impacto esperado no consumo de contexto foi considerado
