"""Run configured quality commands and emit bounded receipts."""

from __future__ import annotations

import json
import re
import subprocess
import time
from datetime import datetime, timezone

from jotta.core.git import tree_fingerprint
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict, load_json, print_json

EXIT_INVALID_PROFILE = 2
ERROR_LINE = re.compile(r"(?i)(error|failed|failure|exception|traceback|assert|expected|fatal|\bE\d{3,}\b)")


def omitted(count: int) -> str:
    return f"... {count} lines omitted; see log_path in the receipt"


def compact(text: str, limit: int = 40) -> list[str]:
    """At most ``limit`` lines: the error lines, or else the last lines, with a marker counting what was left out."""
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    if limit <= 0:
        return []
    errors: list[str] = []
    for line in lines:
        if ERROR_LINE.search(line) and line not in errors:
            errors.append(line)
    if errors:
        kept = errors[:limit]
        if len(lines) > len(kept):
            kept = errors[: limit - 1]
            return [*(line[:500] for line in kept), omitted(len(lines) - len(kept))]
        return [line[:500] for line in kept]
    if len(lines) <= limit:
        return [line[:500] for line in lines]
    tail = lines[len(lines) - (limit - 1) :] if limit > 1 else []
    return [omitted(len(lines) - len(tail)), *(line[:500] for line in tail)]


def execute_profile(
    paths: ProjectPaths, profile: str, max_lines: int = 40, gates: JSONDict | None = None
) -> tuple[JSONDict, int]:
    """Run every command of a quality profile, stopping at the first failure, and write a compact receipt.

    ``gates`` replaces the file on disk, so the hooks run the commands they pin rather than an uncommitted edit.
    """
    data = load_json(paths.gates) if gates is None else gates
    profiles = data.get("profiles", {})
    if profile not in profiles:
        return {"status": "invalid", "profile": profile}, EXIT_INVALID_PROFILE

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    log_dir = paths.runtime / "logs" / stamp
    receipt_dir = paths.runtime / "receipts"
    log_dir.mkdir(parents=True, exist_ok=True)
    receipt_dir.mkdir(parents=True, exist_ok=True)
    receipts: list[JSONDict] = []
    final_code = 0

    commands = profiles[profile]
    result: JSONDict
    if not commands:
        result = {"status": "skipped", "profile": profile, "reason": "no commands configured", "commands": []}
    else:
        for index, command in enumerate(commands, 1):
            started = time.monotonic()
            process = subprocess.run(command, cwd=paths.root, shell=True, text=True, capture_output=True, check=False)
            duration = round(time.monotonic() - started, 2)
            output = (process.stdout or "") + (process.stderr or "")
            log_path = log_dir / f"{index:02d}.log"
            log_path.write_text(output, encoding="utf-8")
            receipts.append(
                {
                    "command": command,
                    "exit_code": process.returncode,
                    "duration_seconds": duration,
                    "summary": compact(output, max_lines),
                    "full_log": paths.relative(log_path),
                }
            )
            if process.returncode != 0:
                final_code = process.returncode
                break
        result = {
            "status": "passed" if final_code == 0 else "failed",
            "profile": profile,
            "duration_seconds": round(sum(item["duration_seconds"] for item in receipts), 2),
            # The files as the commands left them, caches and formatter output included, so a later prepare can
            # tell whether anything changed since this check.
            "tree": tree_fingerprint(paths.root),
            "commands": receipts,
        }

    receipt_path = receipt_dir / f"{stamp}-{profile}.json"
    receipt_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    result["receipt"] = paths.relative(receipt_path)
    return result, final_code


def run_profile(paths: ProjectPaths, profile: str, max_lines: int = 40) -> int:
    """Run a quality profile and print its receipt."""
    result, code = execute_profile(paths, profile, max_lines)
    print_json(result, indent=None if result["status"] == "invalid" else 2)
    return code
