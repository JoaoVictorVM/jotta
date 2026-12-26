"""Propose learnings from what went wrong in a session, and confirm them only with a person's approval.

``scan`` reads four signals and turns each into a ``provisional`` proposal in
``.jotta/runtime/state/learning-proposals.json``:

- a tool call the ``PreToolUse`` hook blocked, from ``.jotta/runtime/logs/hooks.jsonl``;
- a quality command that failed twice with the same first error line, from ``.jotta/runtime/receipts/``;
- a task checkpointed as ``failed`` or ``blocked`` that was later completed, from ``tasks.json``;
- a user message that corrects the agent, from the session transcript the hook names.

The scan is incremental and idempotent: it remembers what it already read, and a signal that matches an existing
proposal adds evidence to it instead of creating another. A rejected proposal stays rejected. ``approve`` is the
only way into ``.jotta/memory/learnings.md``: it writes the entry with ``Status: confirmed``. The ``PreToolUse``
guard keeps the agent from approving, rejecting or editing that file, so the promotion is always a person's call.

``approve --global`` writes to ``~/.jotta/learnings.md`` instead (``$JOTTA_HOME/learnings.md`` when set), for
preferences and lessons that hold in any project. ``relevant_global`` picks the confirmed global entries that apply to
a task: an entry without tags applies everywhere, and a tagged one only when a tag appears in the task's context.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Any

from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, load_json, now, write_json_atomic

PROPOSALS = "learning-proposals.json"
PROJECT_HEADER = "# Learnings\n"
GLOBAL_HEADER = (
    "# Global learnings\n\n"
    "Preferences and lessons that hold in any project. Entries reach this file through "
    "`jotta learn approve --global`, and `jotta prepare` puts the relevant confirmed ones in each task's context "
    "packet: an entry without tags applies to every task, and a tagged one only when a tag appears in the task.\n"
)
MAX_GLOBAL = 10
FIELD = re.compile(r"^-\s+([A-Za-z][A-Za-z ]*):\s*(.*?)\s*$")
DATED = re.compile(r"^\d{4}-\d{2}-\d{2}:\s*")
STATUSES = ("provisional", "confirmed", "rejected")
SCOPES = ("project", "code", "process", "GitHub")
REPEATED_FAILURES = 2
MAX_EVIDENCE = 5
MAX_TEXT = 300
CORRECTION = re.compile(
    r"^\s*(no\b|nope\b|wrong\b|stop\b|don'?t\b|do not\b|never\b|instead\b|actually\b|i said\b|i told you\b"
    r"|that'?s not\b|n[aã]o\b|errado\b|pare\b|para de\b|nunca\b|em vez\b|ao inv[eé]s\b|na verdade\b"
    r"|eu disse\b|j[aá] (disse|falei)\b|isso n[aã]o\b)",
    re.IGNORECASE,
)


def proposals_path(paths: ProjectPaths) -> Path:
    return paths.state / PROPOSALS


def learnings_path(paths: ProjectPaths) -> Path:
    return paths.harness / "memory" / "learnings.md"


def jotta_home() -> Path:
    """The user's Jotta folder: ``$JOTTA_HOME``, or ``~/.jotta``."""
    return Path(os.environ.get("JOTTA_HOME") or Path.home() / ".jotta")


def global_path() -> Path:
    return jotta_home() / "learnings.md"


def tag_list(value: str | None) -> list[str]:
    return [tag.strip().lower() for tag in (value or "").split(",") if tag.strip()]


def parse_entries(text: str) -> list[JSONDict]:
    """The entries of a learnings file: each ``## `` heading with its ``- Field: value`` lines, without the template."""
    entries: list[JSONDict] = []
    current: JSONDict | None = None
    for line in text.splitlines():
        if line.startswith("## "):
            heading = line[3:].strip()
            current = None if heading.lower() == "template" else {"title": DATED.sub("", heading)}
            if current is not None:
                entries.append(current)
        elif current is not None and (match := FIELD.match(line)):
            current[match.group(1).strip().lower().replace(" ", "_")] = match.group(2)
    return entries


def relevant_global(context: str, path: Path | None = None) -> list[JSONDict]:
    """The confirmed global learnings that apply to a task whose context, such as its PRD excerpt, spec and stack,
    is ``context``: those without tags, and those with a tag that appears in it as a word."""
    source = path or global_path()
    try:
        text = source.read_text(encoding="utf-8")
    except OSError:
        return []
    words = set(re.findall(r"[^\W_](?:(?:[^\W_]|[.+#-])*(?:[^\W_]|[+#]))?", context.lower()))
    found = []
    for item in parse_entries(text):
        if str(item.get("status", "")).lower() != "confirmed" or not item.get("learning"):
            continue
        tags = tag_list(item.get("tags"))
        matched = [tag for tag in tags if tag in words]
        if tags and not matched:
            continue
        reason = "matched " + ", ".join(matched) if matched else "applies to every project"
        found.append({"title": item["title"], "learning": item["learning"], "tags": tags, "reason": reason})
    return found[:MAX_GLOBAL]


def load(paths: ProjectPaths) -> JSONDict:
    data = load_json(proposals_path(paths), {})
    data.setdefault("proposals", [])
    data.setdefault("scanned", {})
    return data


def save(paths: ProjectPaths, data: JSONDict) -> None:
    paths.state.mkdir(parents=True, exist_ok=True)
    write_json_atomic(proposals_path(paths), data)


def one_line(text: str, limit: int = MAX_TEXT) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."


def proposal_id(kind: str, key: str) -> str:
    return "L-" + hashlib.sha1(f"{kind}\n{key}".encode()).hexdigest()[:8]


def record(data: JSONDict, kind: str, key: str, fields: JSONDict, evidence: str) -> JSONDict | None:
    """Add ``evidence`` to the proposal of ``kind`` and ``key``, creating it if new; return it when it is new."""
    identifier = proposal_id(kind, key)
    stamp = now()
    for proposal in data["proposals"]:
        if proposal["id"] == identifier:
            proposal["occurrences"] = proposal.get("occurrences", 1) + 1
            proposal["last_seen"] = stamp
            if evidence not in proposal["evidence"] and len(proposal["evidence"]) < MAX_EVIDENCE:
                proposal["evidence"].append(evidence)
            return None
    proposal = {
        "id": identifier,
        "kind": kind,
        "status": "provisional",
        **fields,
        "evidence": [evidence],
        "occurrences": 1,
        "first_seen": stamp,
        "last_seen": stamp,
    }
    data["proposals"].append(proposal)
    return proposal


def jsonl(path: Path) -> list[tuple[int, JSONDict]]:
    """The JSON objects of a JSONL file with their line numbers; malformed lines are skipped."""
    found = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for number, line in enumerate(lines, 1):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict):
            found.append((number, entry))
    return found


def scan_hook_blocks(paths: ProjectPaths, data: JSONDict) -> list[JSONDict]:
    log = paths.runtime / "logs" / "hooks.jsonl"
    seen = int(data["scanned"].get("hooks_line", 0))
    new = []
    entries = jsonl(log)
    for number, entry in entries:
        if number <= seen or entry.get("decision") != "block":
            continue
        rule = str(entry.get("rule") or "unknown")
        attempted = one_line(str(entry.get("input") or ""), 160)
        fields = {
            "title": f"The hook blocked a {rule} action",
            "scope": "process",
            "source": "hook block",
            "learning": f"The {rule} rule blocks {attempted} ({entry.get('reason')}). "
            "Find the allowed way, or ask the user, before trying it again.",
        }
        found = record(data, "hook-block", rule, fields, f"{paths.relative(log)}:{number}")
        if found:
            new.append(found)
    data["scanned"]["hooks_line"] = max([seen, *(number for number, _ in entries)])
    return new


def first_error(command: JSONDict) -> str:
    summary = command.get("summary") or []
    return one_line(str(summary[0]), 200) if summary else f"exit code {command.get('exit_code')}"


def scan_quality_failures(paths: ProjectPaths, data: JSONDict) -> list[JSONDict]:
    folder = paths.runtime / "receipts"
    last = str(data["scanned"].get("receipt", ""))
    counts: dict[str, Any] = data["scanned"].setdefault("failures", {})
    new = []
    receipts = sorted(folder.glob("*.json")) if folder.is_dir() else []
    for receipt in receipts:
        if receipt.name <= last:
            continue
        result = load_json(receipt, {})
        failed = [item for item in result.get("commands", []) if item.get("exit_code") not in (0, None)]
        for command in failed:
            error = first_error(command)
            key = f"{command.get('command')}\n{error}"
            entry = counts.setdefault(hashlib.sha1(key.encode()).hexdigest()[:12], {"count": 0, "evidence": []})
            entry["count"] += 1
            entry["evidence"] = [*entry["evidence"], paths.relative(receipt)][-MAX_EVIDENCE:]
            if entry["count"] < REPEATED_FAILURES:
                continue
            fields = {
                "title": f"`{one_line(str(command.get('command')), 80)}` fails the same way again",
                "scope": "code",
                "source": "repeated quality failure",
                "learning": f"`{command.get('command')}` failed {entry['count']} times with: {error}. "
                "Check for this cause before running it again.",
            }
            found = record(data, "quality-failure", key, fields, paths.relative(receipt))
            if found:
                found["evidence"] = list(entry["evidence"])
                new.append(found)
    if receipts:
        data["scanned"]["receipt"] = max(last, receipts[-1].name)
    return new


def scan_task_retries(paths: ProjectPaths, data: JSONDict) -> list[JSONDict]:
    tasks = load_json(paths.tasks, {}).get("tasks", [])
    new = []
    for task in tasks:
        history = [item for item in task.get("evidence", []) if isinstance(item, dict) and item.get("status")]
        for index, item in enumerate(history):
            if item["status"] not in {"failed", "blocked"}:
                continue
            if not any(later["status"] == "completed" for later in history[index + 1 :]):
                continue
            blocker = one_line(str(item.get("blocker") or item.get("receipt") or "no reason recorded"), 200)
            fields = {
                "title": f"{task.get('id')} was {item['status']} before it completed",
                "scope": "process",
                "source": "task retry",
                "learning": f"{task.get('id')} was {item['status']} ({blocker}) and needed another attempt. "
                "Record what unblocked it so the next task avoids the same stop.",
            }
            key = f"{task.get('id')}\n{item.get('at')}"
            found = record(data, "task-retry", key, fields, f"{paths.relative(paths.tasks)}: {task.get('id')}")
            if found:
                new.append(found)
    return new


def user_text(entry: JSONDict) -> str | None:
    """The text a person typed, from a Claude Code or Codex transcript entry; ``None`` for anything else."""
    if entry.get("type") == "user" and not entry.get("isMeta"):
        content = (entry.get("message") or {}).get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            blocks = [block for block in content if isinstance(block, dict) and block.get("type") == "text"]
            texts = [str(block.get("text", "")) for block in blocks]
            return "\n".join(texts) if texts else None
    payload = entry.get("payload") if entry.get("type") == "response_item" else None
    if isinstance(payload, dict) and payload.get("type") == "message" and payload.get("role") == "user":
        texts = [block.get("text", "") for block in payload.get("content", []) if isinstance(block, dict)]
        return "\n".join(texts) if texts else None
    return None


def scan_corrections(data: JSONDict, transcript: Path | None) -> list[JSONDict]:
    if transcript is None or not transcript.is_file():
        return []
    offsets: dict[str, int] = data["scanned"].setdefault("transcripts", {})
    name = str(transcript)
    seen = offsets.get(name, 0)
    new = []
    entries = jsonl(transcript)
    for number, entry in entries:
        text = user_text(entry) if number > seen else None
        if not text or text.lstrip().startswith("<") or not CORRECTION.match(text):
            continue
        fields = {
            "title": "The user corrected the agent",
            "scope": "project",
            "source": "user correction",
            "learning": one_line(text),
        }
        found = record(data, "user-correction", one_line(text).lower(), fields, f"{transcript.name}:{number}")
        if found:
            new.append(found)
    offsets[name] = max([seen, *(number for number, _ in entries)])
    return new


def scan(paths: ProjectPaths, transcript: Path | None = None) -> list[JSONDict]:
    """Read the new signals since the last scan and return the proposals they created."""
    data = load(paths)
    new = [
        *scan_hook_blocks(paths, data),
        *scan_quality_failures(paths, data),
        *scan_task_retries(paths, data),
        *scan_corrections(data, transcript),
    ]
    data["scanned"]["at"] = now()
    save(paths, data)
    return new


def propose(paths: ProjectPaths, title: str, learning: str, scope: str, evidence: str) -> JSONDict:
    """A proposal written by hand, by a person or an agent; it waits for approval like any other."""
    data = load(paths)
    fields = {"title": one_line(title, 120), "scope": scope, "source": "proposed", "learning": one_line(learning)}
    key = f"{title}\n{learning}"
    record(data, "manual", key, fields, evidence)
    save(paths, data)
    return find(data, proposal_id("manual", key))


def pending(paths: ProjectPaths) -> list[JSONDict]:
    return [item for item in load(paths)["proposals"] if item.get("status") == "provisional"]


def find(data: JSONDict, identifier: str) -> JSONDict:
    for proposal in data["proposals"]:
        if isinstance(proposal, dict) and proposal.get("id") == identifier:
            return proposal
    raise KeyError(f"no learning proposal {identifier}")


def entry(proposal: JSONDict, applies_to: str, tags: list[str] | None = None, project: str | None = None) -> str:
    evidence = "; ".join(proposal.get("evidence", [])[:3]) or "none recorded"
    origin = f" in {project}" if project else ""
    return (
        f"## {date.today().isoformat()}: {proposal['title']}\n\n"
        f"- Scope: {proposal['scope']}\n"
        "- Status: confirmed\n"
        f"- Source: {proposal['source']}, approved by a person{origin}\n"
        f"- Evidence: {evidence}\n"
        f"- Learning: {proposal['learning']}\n"
        f"- Applies to: {applies_to}\n" + (f"- Tags: {', '.join(tags)}\n" if tags else "")
    )


def write_entry(path: Path, text: str, header: str = PROJECT_HEADER) -> None:
    """Add ``text`` before the template section of a learnings file, or at its end, creating it with ``header``."""
    current = path.read_text(encoding="utf-8") if path.is_file() else header
    marker = "\n## Template"
    if marker in current:
        head, tail = current.split(marker, 1)
        updated = f"{head.rstrip()}\n\n{text}\n## Template{tail}"
    else:
        updated = f"{current.rstrip()}\n\n{text}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(updated, encoding="utf-8", newline="\n")


def approve(
    paths: ProjectPaths,
    identifier: str,
    *,
    title: str | None = None,
    learning: str | None = None,
    scope: str | None = None,
    applies_to: str | None = None,
    global_: bool = False,
    tags: list[str] | None = None,
) -> JSONDict:
    """Confirm a proposal, with a person's edits, and write it to the project's ``learnings.md``, or with
    ``global_`` to the global file, where ``tags`` limit the tasks it reaches."""
    data = load(paths)
    proposal = find(data, identifier)
    if proposal["status"] != "provisional":
        raise ValueError(f"{identifier} is already {proposal['status']}")
    if tags and not global_:
        raise ValueError("tags apply only to a global learning; add --global")
    edits = {"title": title, "learning": learning, "scope": scope}
    proposal.update({key: value for key, value in edits.items() if value})
    if global_:
        text = entry(proposal, applies_to or "any project", tags, project=paths.root.name)
        write_entry(global_path(), text, GLOBAL_HEADER)
    else:
        write_entry(learnings_path(paths), entry(proposal, applies_to or "agents working in this project"))
    proposal.update({"status": "confirmed", "decided_at": now(), "destination": "global" if global_ else "project"})
    save(paths, data)
    return proposal


def reject(paths: ProjectPaths, identifier: str, reason: str | None = None) -> JSONDict:
    """Reject a proposal; a later scan never reopens it."""
    data = load(paths)
    proposal = find(data, identifier)
    if proposal["status"] != "provisional":
        raise ValueError(f"{identifier} is already {proposal['status']}")
    proposal.update({"status": "rejected", "decided_at": now(), "reason": reason})
    save(paths, data)
    return proposal
