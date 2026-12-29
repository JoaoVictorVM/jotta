#!/usr/bin/env python3
"""Check that the documentation only cites files, commands and flags that exist.

It reads every Markdown file Git tracks: the docs, the READMEs and the skills, workflows, guides and cases that
``jotta install`` copies into projects. In each one it checks:

- **links:** a relative Markdown link, or a URL of a file on this repository's main branch, points to a file or folder
  that exists;
- **paths:** an inline code span that names a path under a known root, such as ``src/``, ``docs/`` or ``.jotta/``,
  exists in the repository or, for the installed harness, in ``src/jotta/templates/``;
- **commands:** a ``jotta`` command, in an inline code span or in a code block, names a command and subcommands
  the CLI has, and only flags they accept.

Paths that Jotta creates at run time, such as ``.jotta/runtime/`` or ``.claude/``, and spans with placeholders
such as ``<task>`` or ``*`` are skipped. The command needs the package installed, since it reads the CLI parser.
"""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "src" / "jotta" / "templates"
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
# README.md is also the PyPI page, where relative links break, so it links to the repository by URL.
REPOSITORY = "https://github.com/JoaoVictorVM/jotta/blob/main/"
CODE_SPAN = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
FENCE = re.compile(r"^\s*(```|~~~)")
PATH_ROOTS = (".jotta/", ".planning/", "src/", "docs/", "evals/", "scripts/", "tests/", ".github/")
# In the installed harness, other roots such as src/ name files of the user's project, not of this repository.
TEMPLATE_ROOTS = (".jotta/", ".planning/")
# Paths a run, the user or an agent creates in the project.
GENERATED = (
    ".jotta/runtime",
    ".jotta/init.",
    ".planning/features/",
    ".planning/changes/",
    ".planning/research/",
    ".planning/archive/",
    ".planning/commit-plans/",
)
# Example artifacts and fixture apps describe other projects.
SKIPPED_FOLDERS = ("evals/judges/calibration/", "evals/fixtures/")
PLACEHOLDER = re.compile(r"[<>*{}$~\[\]]|\.\.\.|YYYY|NNN")
SKIPPED_FILES = {"CHANGELOG.md"}


@dataclass(frozen=True)
class Problem:
    file: str
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.file}:{self.line}: {self.message}"


def tracked_markdown(root: Path = ROOT) -> list[Path]:
    """The Markdown files Git tracks, without the changelog, which records history, the example artifacts and the
    fixture apps."""
    result = subprocess.run(
        ["git", "ls-files", "*.md"], cwd=root, capture_output=True, text=True, check=True, encoding="utf-8"
    )
    names = [line for line in result.stdout.splitlines() if line and not line.startswith(SKIPPED_FOLDERS)]
    return [root / name for name in names if Path(name).name not in SKIPPED_FILES and (root / name).is_file()]


def lines_with_context(text: str) -> Iterator[tuple[int, str, bool]]:
    """Each line with its number and whether it is inside a fenced code block."""
    fenced = False
    for number, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line):
            fenced = not fenced
            continue
        yield number, line, fenced


def link_problems(path: Path, number: int, line: str, root: Path = ROOT) -> list[str]:
    problems = []
    for target in LINK.findall(line):
        base = root if target.startswith(REPOSITORY) else path.parent
        local = target.removeprefix(REPOSITORY)
        if re.match(r"^[a-z][a-z0-9+.-]*:", local) or local.startswith("#"):
            continue
        clean = local.split("#", 1)[0]
        if clean and not (base / clean).exists():
            problems.append(f"link to a missing file: {target}")
    return problems


def path_exists(candidate: str, path: Path, root: Path = ROOT) -> bool:
    """Whether ``candidate`` exists: a harness path in the templates, any other in the repository.

    A harness path never resolves against the repository root, where a local, untracked ``.planning/`` or
    ``.jotta/`` would hide a reference the installed harness does not have.
    """
    relative = candidate.rstrip("/")
    base = root / TEMPLATES.relative_to(ROOT) if candidate.startswith(TEMPLATE_ROOTS) else root
    return (base / relative).exists() or (path.parent / relative).exists()


def path_problems(path: Path, span: str, root: Path = ROOT) -> list[str]:
    candidate = span.strip()
    roots = TEMPLATE_ROOTS if path.is_relative_to(root / TEMPLATES.relative_to(ROOT)) else PATH_ROOTS
    if " " in candidate or not candidate.startswith(roots) or PLACEHOLDER.search(candidate):
        return []
    if candidate.startswith(GENERATED):
        return []
    if path_exists(candidate, path, root):
        return []
    return [f"path that does not exist: {candidate}"]


def subparsers(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def options(parser: argparse.ArgumentParser) -> set[str]:
    return set(parser._option_string_actions)


def command_problems(command: str, parser: argparse.ArgumentParser) -> list[str]:
    """What is wrong with one ``jotta`` command line, checked against the CLI parser."""
    try:
        words = shlex.split(command.split(" #", 1)[0], posix=True)
    except ValueError:
        return []
    if not words or words[0] != "jotta":
        return []
    words = words[1:]
    current, chain, accepted = parser, ["jotta"], options(parser)
    index = 0
    while index < len(words):
        word = words[index]
        if word in {"|", "&&", ";", "||", ">"}:
            break
        if word.startswith("-"):
            flag = word.split("=", 1)[0]
            if PLACEHOLDER.search(flag):
                index += 1
                continue
            if flag not in accepted:
                return [f"`{' '.join(chain)}` has no option {flag}"]
            action = current._option_string_actions.get(flag) or parser._option_string_actions.get(flag)
            takes_value = action is not None and action.nargs != 0 and "=" not in word
            index += 2 if takes_value else 1
            continue
        choices = subparsers(current)
        if not choices:
            index += 1
            continue
        if PLACEHOLDER.search(word):
            break
        if word not in choices:
            return [f"`{' '.join(chain)}` has no command {word}"]
        current = choices[word]
        chain.append(word)
        accepted |= options(current)
        index += 1
    return []


def commands_in(line: str, fenced: bool) -> list[str]:
    """The ``jotta`` command lines in a line: the whole line in a code block, or each code span outside one."""
    if fenced:
        stripped = line.strip().removeprefix("$ ")
        return [stripped] if stripped.startswith("jotta ") or stripped == "jotta" else []
    return [span for span in CODE_SPAN.findall(line) if span.startswith("jotta ")]


def check_file(path: Path, parser: argparse.ArgumentParser, root: Path = ROOT) -> list[Problem]:
    text = path.read_text(encoding="utf-8")
    name = path.relative_to(root).as_posix()
    problems = []
    for number, line, fenced in lines_with_context(text):
        messages = [] if fenced else link_problems(path, number, line, root)
        if not fenced:
            for span in CODE_SPAN.findall(line):
                messages += path_problems(path, span, root)
        for command in commands_in(line, fenced):
            messages += command_problems(command, parser)
        problems += [Problem(name, number, message) for message in messages]
    return problems


def main(argv: list[str] | None = None) -> int:
    from jotta.cli import build_parser

    parser = build_parser()
    files = [Path(item).resolve() for item in argv] if argv else tracked_markdown()
    problems = [problem for path in files for problem in check_file(path, parser)]
    for problem in problems:
        print(problem)
    if problems:
        print(f"DOC CHECK FAILED: {len(problems)} references to files, commands or flags that do not exist")
        return 1
    print(f"DOC CHECK OK: {len(files)} Markdown files inspected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
