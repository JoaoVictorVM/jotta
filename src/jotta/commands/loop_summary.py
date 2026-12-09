"""The summary ``jotta loop`` leaves when it stops: what ran, why it stopped and what to do next.

It goes to ``.jotta/runtime/state/loop-summary.md`` for people, next to the full state in ``loop.json``.
"""

from __future__ import annotations

from jotta.commands import status
from jotta.core.paths import ProjectPaths
from jotta.core.state import JSONDict

NEXT_STEPS = {
    "completed": "The scope is done and checked. Review the changes and deliver them.",
    "limit": "Run `jotta loop` again with the same options to continue from where it stopped.",
    "red": "Fix the project until `jotta session start` is green, then run `jotta loop` again.",
    "blocked": (
        "A person must resolve what blocks the tasks above. Once a human gate is cleared, set the task back with "
        "`jotta checkpoint --task <id> --status in-progress --evidence <decision>` and run `jotta loop` again."
    ),
    "budget": "The budget guard stopped the run. Raise the budget in .jotta/policy/budget.json or wait, then resume.",
    "failed": (
        "Look at the failed task's last log and evidence, fix the cause, set the task back with "
        "`jotta checkpoint --task <id> --status in-progress --evidence <fix>` and run `jotta loop` again."
    ),
}


def tasks_table(state: JSONDict) -> list[str]:
    """One row per task the loop attempted: attempts, last outcome and gate."""
    rows: dict[str, JSONDict] = {}
    for attempt in state["attempts"]:
        row = rows.setdefault(attempt["task"], {"attempts": 0})
        row["attempts"] = attempt["attempt"]
        row["outcome"] = attempt["outcome"]
        gate = attempt.get("gate")
        row["gate"] = f"{gate['profile']} {gate['status']}" if gate else "-"
    if not rows:
        return ["No task was attempted."]
    lines = ["| Task | Attempts | Outcome | Gate |", "|---|---|---|---|"]
    lines += [f"| {task} | {row['attempts']} | {row['outcome']} | {row['gate']} |" for task, row in rows.items()]
    return lines


def checks_lines(state: JSONDict) -> list[str]:
    checks = state.get("scope_checks")
    if not checks:
        return ["Not run: the scope did not finish."]
    full = checks["full"]
    lines = [f"- `full`: {full['status']} ({full.get('receipt')})"]
    lines += [f"    {line}" for line in full.get("output", [])]
    review = checks.get("final_qa")
    if review is None:
        lines.append("- Final QA: skipped")
    else:
        lines.append(f"- Final QA: {review.get('verdict')}, {review.get('reason')}")
    return lines


def usage_lines(paths: ProjectPaths) -> list[str]:
    """The measured tokens and cost of the run, when the agents' transcripts are available."""
    try:
        measured = status.collect(paths)["measured"]
    except (OSError, ValueError, KeyError):
        measured = None
    if not measured or not measured.get("transcripts"):
        return ["No transcript was found, so the run has no measured usage."]
    totals = measured["totals"]
    cost = totals.get("estimated_cost_usd")
    priced = "" if not totals.get("unpriced_messages") else f", {totals['unpriced_messages']} messages without a price"
    return [
        f"- Input tokens: {totals.get('input_tokens', 0)}, output tokens: {totals.get('output_tokens', 0)}",
        f"- Estimated cost: USD {cost:.4f}{priced}" if cost is not None else "- Estimated cost: unknown",
    ]


def render(paths: ProjectPaths, state: JSONDict) -> str:
    scope = f"wave {state['wave']}" if state.get("wave") is not None else "every ready task"
    lines = [
        f"# Jotta loop {state['loop_id']}: {state['status']}",
        "",
        f"**Stopped:** {state['stop_reason']}",
        "",
        f"- Scope: {scope}",
        f"- Agent: {state['agent']}" + (f" ({state['model']})" if state.get("model") else ""),
        f"- Profile: {state['profile']}",
        f"- Started: {state['started_at']}, finished: {state['finished_at']}",
        f"- Agent runs: {state['iterations']}"
        + (f" of {state['max_iterations']}" if state.get("max_iterations") else ""),
        f"- Completed: {', '.join(state['completed']) or 'none'}",
        "- Isolation: "
        + (
            "the Jotta devcontainer"
            if state.get("container")
            else "none; autonomous runs belong in the reference container (`jotta devcontainer init`)"
        ),
        "",
        "## Tasks",
        "",
        *tasks_table(state),
    ]
    if state["blocked"]:
        lines += ["", "## Blocked", "", *[f"- {item['reason']}" for item in state["blocked"]]]
    lines += ["", "## Scope checks", "", *checks_lines(state), "", "## Usage", "", *usage_lines(paths)]
    lines += ["", "## Next", "", NEXT_STEPS.get(state["status"], "")]
    return "\n".join(lines) + "\n"


def write(paths: ProjectPaths, state: JSONDict) -> None:
    path = paths.state / "loop-summary.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(paths, state), encoding="utf-8")
