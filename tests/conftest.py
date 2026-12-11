from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from jotta.core.paths import templates_root

PRD = """# PRD

| ID | Feature | Priority | Dependencies |
|---|---|---|---|
| F01 | Login com OAuth | 1 | none |
| F02 | Lista de tarefas | 2 | F01 |
| F03 | Tela inicial | 3 | - |

**Wave 1**: F01, F03
**Wave 2**: F02
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A consumer project with the harness template and a small PRD."""
    root = tmp_path / "project"
    shutil.copytree(templates_root(), root, ignore=shutil.ignore_patterns("runtime", "__pycache__"))
    (root / ".planning" / "PRD.md").write_text(PRD, encoding="utf-8")
    return root


@pytest.fixture(autouse=True)
def agent_homes(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point transcript discovery and the global learnings at empty folders, so no test reads the sessions or the
    learnings of the machine running it."""
    home = tmp_path_factory.mktemp("agent-homes")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / "claude"))
    monkeypatch.setenv("CODEX_HOME", str(home / "codex"))
    monkeypatch.setenv("JOTTA_HOME", str(home / "jotta"))
