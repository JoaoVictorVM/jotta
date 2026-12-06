"""Rough context size estimates for packets and skill bundles, and the context target of each phase."""

from __future__ import annotations

from pathlib import Path

from jotta.core.config import integer, section
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict

# Tokens a phase of one task should read, summed over every model request: input plus cache reads and writes.
# They are starting values; compare them with the eval results and adjust them in config.yaml.
PHASE_TARGETS: dict[str, int | None] = {
    "planning": 200_000,
    "research": 150_000,
    "spec": 150_000,
    "implementation": 800_000,
    "quality": 150_000,
    "review": 200_000,
}
CONTEXT_FIELDS = ("input_tokens", "cache_read_tokens", "cache_creation_tokens")


def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


def profile_token_estimates(skills: Path) -> dict[str, int]:
    """Estimate the static skill context each profile loads."""
    paths = {
        "lean": [
            skills / "research" / "SKILL.md",
            skills / "spec-writer" / "SKILL.md",
            skills / "spec-writer" / "references" / "lean.md",
            skills / "implement-feature" / "SKILL.md",
            skills / "implement-feature" / "references" / "lean.md",
        ],
        "strict": [
            skills / "spec-writer" / "SKILL.md",
            skills / "spec-writer" / "references" / "manual-classic.md",
            skills / "implement-feature" / "SKILL.md",
            skills / "implement-feature" / "references" / "manual-classic-and-strict.md",
        ],
    }
    return {
        name: sum(estimate_tokens(path.read_text(encoding="utf-8")) for path in files if path.exists())
        for name, files in paths.items()
    }


def phase_targets(paths: ProjectPaths) -> dict[str, int | None]:
    """``context.phase_targets`` from ``config.yaml`` over the defaults; ``null`` turns a target off."""
    values = section(paths, "context", "phase_targets")
    return {stage: integer(values, stage, PHASE_TARGETS.get(stage)) for stage in {**PHASE_TARGETS, **values}}


def context_tokens(totals: JSONDict) -> int:
    """The tokens the model read: input plus cache reads and writes."""
    return sum(int(totals.get(name) or 0) for name in CONTEXT_FIELDS)
