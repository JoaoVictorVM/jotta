"""The research phase: a compact map of the existing code that a lean spec reads instead of exploring again.

Before a lean spec in a project that already has code, the researcher writes ``.planning/research/<feature>.md``
with the files and lines the feature touches, the patterns to follow and the decisions already made. ``check``
validates it: the required sections, references to files and lines that exist, and a size limit, so the spec starts
from a short, verifiable map instead of rereading the repository.

``planning.research`` in ``config.yaml`` is ``auto`` (research when the project has code) or ``off``, and
``planning.research_max_tokens`` limits the size of a research file.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from jotta.core.config import integer, section
from jotta.core.context import estimate_tokens
from jotta.core.paths import ProjectPaths
from jotta.core.prd import feature_folder
from jotta.core.state import JSONDict

MODES = ("auto", "off")
DEFAULT_MAX_TOKENS = 1500
SECTIONS = ("Files", "Patterns", "Decisions")
REFERENCE = re.compile(r"`([^`\s:]+):(\d+)(?:-(\d+))?`")
NOT_CODE = {".jotta", ".planning", ".git", ".claude", ".codex", ".agents", ".opencode", "node_modules"}
CODE_SUFFIXES = {
    ".c", ".cc", ".cpp", ".cs", ".dart", ".ex", ".exs", ".go", ".h", ".hpp", ".java", ".js", ".jsx", ".kt", ".lua",
    ".m", ".mjs", ".php", ".py", ".rb", ".rs", ".scala", ".sh", ".sql", ".svelte", ".swift", ".ts", ".tsx", ".vue",
}  # fmt: skip
STATUSES = {
    "present": "The research file is valid: read it before the spec and do not explore the code again.",
    "missing": "Run `jotta prepare {task} --role researcher`, write the research file, check it with "
    "`jotta research check {task}`, then prepare the spec again.",
    "invalid": "Fix the research file until `jotta research check {task}` passes, then prepare the spec again.",
    "not-needed": "The project has no code yet, so there is nothing to research.",
    "off": "planning.research is off in config.yaml.",
}


def settings(paths: ProjectPaths) -> JSONDict:
    values = section(paths, "planning")
    mode = values.get("research", "auto")
    return {
        "mode": mode if mode in MODES else "auto",
        "max_tokens": integer(values, "research_max_tokens", DEFAULT_MAX_TOKENS),
    }


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "feature"


def research_path(paths: ProjectPaths, feature: JSONDict) -> Path:
    """``.planning/research/<feature folder>.md``, named like the feature's planning folder when it exists."""
    folder = feature_folder(paths.planning, feature)
    name = folder.name if folder else f"{feature['id']}-{slug(str(feature.get('name', '')))}"
    return paths.planning / "research" / f"{name}.md"


def project_files(root: Path) -> list[str]:
    """The project's files, tracked or not but never ignored, relative to ``root``."""
    try:
        listed = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard", "-z"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        listed = None
    if listed is not None and listed.returncode == 0:
        return [name for name in listed.stdout.split("\0") if name]
    return [path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()]


def has_code(root: Path) -> bool:
    """Whether the project has source code outside the harness and agent folders."""
    for name in project_files(root):
        parts = Path(name).parts
        if parts and not NOT_CODE.intersection(parts) and Path(name).suffix.lower() in CODE_SUFFIXES:
            return True
    return False


def sections(text: str) -> dict[str, list[str]]:
    """The lines under each ``## `` heading."""
    found: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = found.setdefault(line[3:].strip(), [])
        elif current is not None and line.strip():
            current.append(line)
    return found


def reference_errors(paths: ProjectPaths, text: str) -> list[str]:
    """Each ``path:line`` or ``path:start-end`` reference must name a project file and lines inside it."""
    errors = []
    for name, start, end in REFERENCE.findall(text):
        target = (paths.root / name).resolve()
        if paths.root.resolve() not in target.parents or not target.is_file():
            errors.append(f"`{name}` is not a file of the project")
            continue
        lines = len(target.read_text(encoding="utf-8", errors="replace").splitlines())
        first, last = int(start), int(end or start)
        if not 1 <= first <= last <= lines:
            errors.append(f"`{name}:{start}{'-' + end if end else ''}` is outside the file's {lines} lines")
    return errors


def validate(paths: ProjectPaths, text: str, max_tokens: int | None) -> list[str]:
    found = sections(text)
    errors = [f"missing the `## {name}` section" for name in SECTIONS if not found.get(name)]
    if found.get("Files") and not REFERENCE.search("\n".join(found["Files"])):
        errors.append("the `## Files` section cites no `path:line` reference")
    errors += reference_errors(paths, text)
    tokens = estimate_tokens(text)
    if max_tokens is not None and tokens > max_tokens:
        errors.append(f"about {tokens} tokens, over the limit of {max_tokens}; keep only what the spec needs")
    return errors


def check(paths: ProjectPaths, feature: JSONDict) -> JSONDict:
    """Where the feature's research stands: ``present``, ``missing``, ``invalid``, ``not-needed`` or ``off``."""
    config = settings(paths)
    path = research_path(paths, feature)
    result: JSONDict = {"path": paths.relative(path), "errors": [], "estimated_tokens": None}
    if config["mode"] == "off":
        status = "off"
    elif path.is_file():
        text = path.read_text(encoding="utf-8")
        result["estimated_tokens"] = estimate_tokens(text)
        result["errors"] = validate(paths, text, config["max_tokens"])
        status = "invalid" if result["errors"] else "present"
    else:
        status = "missing" if has_code(paths.root) else "not-needed"
    return {"status": status, **result, "instruction": STATUSES[status].format(task=feature["id"])}


def required(result: JSONDict) -> bool:
    """Whether a lean spec must wait for the research."""
    return result["status"] in {"missing", "invalid"}
