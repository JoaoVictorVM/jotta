from __future__ import annotations

import subprocess
from pathlib import Path

from jotta.core.git import tree_fingerprint


def git(root: Path, *args: str) -> str:
    identity = ["-c", "user.name=Jotta Test", "-c", "user.email=test@jotta.invalid"]
    result = subprocess.run(["git", *identity, *args], cwd=root, check=True, capture_output=True, text=True)
    return result.stdout


def test_the_fingerprint_follows_the_files_not_the_commits(tmp_path: Path) -> None:
    assert tree_fingerprint(tmp_path) is None
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "app.py").write_text("print('app')\n", encoding="utf-8")
    first = tree_fingerprint(repo)
    assert first is not None

    (repo / ".jotta").mkdir()
    (repo / ".jotta" / "state.json").write_text("{}", encoding="utf-8")
    (repo / ".planning").mkdir()
    (repo / ".planning" / "PRD.md").write_text("# PRD\n", encoding="utf-8")
    assert tree_fingerprint(repo) == first

    (repo / "new.py").write_text("x = 1\n", encoding="utf-8")
    changed = tree_fingerprint(repo)
    assert changed not in {None, first}
    git(repo, "add", "app.py", "new.py")
    git(repo, "commit", "-qm", "feat: novo arquivo")
    assert tree_fingerprint(repo) == changed
    assert git(repo, "status", "--porcelain", "--", "app.py", "new.py") == ""
    assert git(repo, "stash", "list") == ""
