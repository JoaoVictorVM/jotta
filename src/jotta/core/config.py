"""Read settings from ``.jotta/config.yaml`` without a YAML dependency.

The file is simple block-style YAML, so a section is read as the scalar values directly under a nested mapping.
"""

from __future__ import annotations

import re

from jotta.core.paths import ProjectPaths

KEY_VALUE = re.compile(r"^(\s*)([A-Za-z0-9_.-]+):\s*(.*?)\s*$")


def unquote(value: str) -> str:
    """``value`` without the quotes around it, keeping quotes that only open or close part of it."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'" and value[0] not in value[1:-1]:
        return value[1:-1]
    return value


def yaml_section(text: str, *keys: str) -> dict[str, str]:
    """The scalar values directly under the nested mapping ``keys`` of a simple block-style YAML document."""
    path: list[tuple[int, str]] = []
    values: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = KEY_VALUE.match(line.split(" #", 1)[0])
        if match is None:
            continue
        indent, key, value = len(match.group(1)), match.group(2), match.group(3)
        while path and path[-1][0] >= indent:
            path.pop()
        if tuple(name for _, name in path) == keys and value:
            values[key] = unquote(value)
        if not value:
            path.append((indent, key))
    return values


def section(paths: ProjectPaths, *keys: str) -> dict[str, str]:
    """The section ``keys`` of the project's ``config.yaml``, empty when the file is missing or unreadable."""
    try:
        text = (paths.harness / "config.yaml").read_text(encoding="utf-8")
    except OSError:
        return {}
    return yaml_section(text, *keys)


def integer(values: dict[str, str], key: str, default: int | None) -> int | None:
    """``values[key]`` as a non-negative integer, ``None`` for ``null``, or ``default`` when missing or invalid."""
    raw = values.get(key)
    if raw is None:
        return default
    if raw.lower() in {"null", "none", "~"}:
        return None
    try:
        return max(0, int(raw))
    except ValueError:
        return default
