"""Thin wrappers around the git command line."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

# The harness folders change with every run, so they never count as a change to the project's code.
HARNESS_FOLDERS = (".jotta", ".planning")


def run_git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)


def in_git(root: Path) -> bool:
    return run_git(root, "rev-parse", "--is-inside-work-tree").returncode == 0


def tree_fingerprint(root: Path) -> str | None:
    """The Git tree id of the working tree, untracked files included, or ``None`` outside a Git repository.

    It stages everything in a copy of the index, so the real index, the stash and the history stay untouched. Two
    equal fingerprints mean the same files, whether committed or not; ignored files and the harness folders do not
    count.
    """
    found = run_git(root, "rev-parse", "--git-path", "index")
    if found.returncode != 0:
        return None
    index = Path(found.stdout.strip())
    index = index if index.is_absolute() else root / index
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "index"
        if index.is_file():
            shutil.copyfile(index, copy)
        env = {**os.environ, "GIT_INDEX_FILE": str(copy)}
        steps = (["add", "-A"], ["rm", "-r", "-q", "--cached", "--ignore-unmatch", *HARNESS_FOLDERS], ["write-tree"])
        for args in steps:
            result = subprocess.run(
                ["git", "-C", str(root), *args], capture_output=True, text=True, check=False, env=env
            )
            if result.returncode != 0:
                return None
        return result.stdout.strip() or None
