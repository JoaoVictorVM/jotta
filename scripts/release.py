"""Check a release tag and print its release notes from ``CHANGELOG.md``.

The release workflow runs this script when a ``v*`` tag is pushed:

- ``check <tag>`` fails unless the tag is ``v`` followed by the package version in ``src/jotta/__init__.py``, the
  version is a final release (no ``.dev``, ``a``, ``b`` or ``rc`` part) and ``CHANGELOG.md`` has a section for it;
- ``notes <tag>`` prints that section, which becomes the body of the GitHub release.

A changelog section starts with ``## <version>``, optionally followed by `` - <date>``, and ends at the next
``## `` heading.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = Path("src") / "jotta" / "__init__.py"
CHANGELOG = Path("CHANGELOG.md")
VERSION = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.M)
FINAL = re.compile(r"^\d+\.\d+\.\d+$")


class ReleaseError(ValueError):
    """Raised when a tag cannot be released."""


def package_version(root: Path = ROOT) -> str:
    match = VERSION.search((root / VERSION_FILE).read_text(encoding="utf-8"))
    if match is None:
        raise ReleaseError(f"no __version__ in {VERSION_FILE.as_posix()}")
    return match.group(1)


def version_of(tag: str) -> str:
    if not tag.startswith("v"):
        raise ReleaseError(f"the tag {tag} does not start with v")
    return tag[1:]


def changelog_section(version: str, root: Path = ROOT) -> str:
    """The body of the ``## <version>`` section of the changelog, without its heading."""
    lines = (root / CHANGELOG).read_text(encoding="utf-8").splitlines()
    heading = re.compile(rf"^## {re.escape(version)}(?:\s+-\s+\S.*)?\s*$")
    start = next((index for index, line in enumerate(lines) if heading.match(line)), None)
    if start is None:
        raise ReleaseError(f"{CHANGELOG.as_posix()} has no section `## {version}`; rename `## Unreleased` first")
    end = next((index for index in range(start + 1, len(lines)) if lines[index].startswith("## ")), len(lines))
    body = "\n".join(lines[start + 1 : end]).strip()
    if not body:
        raise ReleaseError(f"the section `## {version}` of {CHANGELOG.as_posix()} is empty")
    return body + "\n"


def check(tag: str, root: Path = ROOT) -> str:
    """The version a tag releases, after checking it against the package and the changelog."""
    version = version_of(tag)
    current = package_version(root)
    if version != current:
        raise ReleaseError(f"the tag {tag} does not match the package version {current} in {VERSION_FILE.as_posix()}")
    if not FINAL.match(version):
        raise ReleaseError(f"{version} is not a final MAJOR.MINOR.PATCH version")
    changelog_section(version, root)
    return version


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["check", "notes"])
    parser.add_argument("tag", help="the release tag, such as v0.6.0")
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            print(f"RELEASE OK: {check(args.tag, root)}")
        else:
            sys.stdout.write(changelog_section(version_of(args.tag), root))
    except (OSError, ReleaseError) as exc:
        print(f"RELEASE FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
