"""Run every case for each profile and model, and summarize the results for ``evals/results/``.

A matrix run calls ``run_case`` once per case, model, profile and repetition. Then it writes two files to
``evals/results/<date>/``, which are meant to be versioned:

- ``summary.json`` holds, for each combination, the success rate, the cost, the time, the retries, the gates
  that fired and the judge's mean scores, the result of each case, and one compact row per run;
- ``summary.md`` holds the same summary as Markdown tables.

With a cost limit, the matrix starts no new run once the runs so far have cost that much. The check happens between
runs, so the last run can take the total past the limit. A run that used a model without a price also stops the
matrix, since its cost is unknown.

The files keep no local path, so they can be published. The run folders with the workspaces and transcripts stay
where ``jotta eval run`` writes them.
"""

from __future__ import annotations

import sys
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path

from jotta import __version__
from jotta.core.state import JSONDict, write_json_atomic
from jotta.evals.cases import CaseError
from jotta.evals.runner import Sandbox, run_case

RunCase = Callable[..., JSONDict]


def run_matrix(
    selected: list[JSONDict],
    cases: list[JSONDict],
    evals: Path,
    output: Path,
    sandbox: Sandbox,
    *,
    agent: str,
    models: list[str],
    profiles: list[str],
    repeat: int,
    timeout: float,
    pricing: Path | None = None,
    run: RunCase = run_case,
    progress: Callable[[str], None] | None = None,
    judge: Callable[[JSONDict, Path, Path], JSONDict] | None = None,
    max_cost: float | None = None,
) -> list[JSONDict]:
    """One compact row per run, in the order the runs happened. A run that cannot start becomes a failed row.

    With ``max_cost``, no run starts once the agents and the judge have cost that much in dollars, or once a run used
    a model without a price.
    """
    plan = [
        (case, model, profile, repetition)
        for model in models
        for profile in profiles
        for case in selected
        for repetition in range(1, repeat + 1)
    ]
    rows: list[JSONDict] = []
    for index, (case, model, profile, repetition) in enumerate(plan, start=1):
        reason = stop_reason(rows, max_cost)
        if reason is not None:
            if progress is not None:
                progress(stop_message(reason, max_cost, len(rows), len(plan)))
            break
        try:
            result = run(
                case,
                cases,
                evals,
                output,
                sandbox,
                agent=agent,
                model=model,
                profile=profile,
                timeout=timeout,
                pricing=pricing,
                judge=judge,
            )
            row = run_row(result, repetition)
        except CaseError as exc:
            row = error_row(case, agent, model, profile, repetition, without_paths(str(exc), evals, output))
        rows.append(row)
        if progress is not None:
            outcome = "error" if row["error"] else "passed" if row["passed"] else "failed"
            progress(
                f"[{index}/{len(plan)}] {case['id']} {model} {profile} #{repetition}: "
                f"{outcome} ({row['duration_seconds']:.0f} s)"
            )
    return rows


def planned_runs(*, selected: int, models: int, profiles: int, repeat: int) -> int:
    return selected * models * profiles * repeat


def spent(rows: list[JSONDict]) -> float:
    """What the runs in ``rows`` cost in dollars: the agents' estimate plus the judge."""
    return sum(float(row["estimated_cost_usd"]) + float(row.get("judge_cost_usd") or 0.0) for row in rows)


def stop_reason(rows: list[JSONDict], max_cost: float | None) -> str | None:
    """Why the cost limit stops the matrix after ``rows``: ``unpriced-model``, ``cost-limit`` or ``None``."""
    if max_cost is None:
        return None
    if any(row["unpriced_messages"] for row in rows):
        return "unpriced-model"
    return "cost-limit" if spent(rows) >= max_cost else None


def stop_message(reason: str, max_cost: float | None, done: int, planned: int) -> str:
    if reason == "unpriced-model":
        return (
            f"stopped after {done} of {planned} runs: a model has no price, "
            f"so the cost limit of ${max_cost or 0:.2f} cannot be enforced"
        )
    return f"stopped after {done} of {planned} runs: the cost limit of ${max_cost or 0:.2f} was reached"


def judged(result: JSONDict, artifact: str, key: str) -> float | None:
    """One value of the judge's verdict on ``artifact``, or ``None`` when it was skipped or failed."""
    verdict = (result.get("judge") or {}).get(artifact) or {}
    value = verdict.get(key)
    return float(value) if isinstance(value, (int, float)) else None


def run_row(result: JSONDict, repetition: int) -> JSONDict:
    usage = result["usage"]
    judge_cost = sum(judged(result, artifact, "cost_usd") or 0.0 for artifact in ("spec", "review"))
    return {
        "case": result["case"],
        "agent": result["agent"],
        "model": result["model"],
        "profile": result["profile"],
        "repetition": repetition,
        "passed": bool(result["passed"]),
        "checks": result["checks"],
        "duration_seconds": result["duration_seconds"],
        "timed_out": result["timed_out"],
        "estimated_cost_usd": usage["totals"]["estimated_cost_usd"],
        "unpriced_messages": usage["totals"]["unpriced_messages"],
        "input_tokens": usage["totals"]["input_tokens"],
        "output_tokens": usage["totals"]["output_tokens"],
        "cache_read_tokens": usage["totals"]["cache_read_tokens"],
        "cache_creation_tokens": usage["totals"]["cache_creation_tokens"],
        "retries": result["retries"],
        "gates": result["gates"],
        "effective_profile": result["state"]["effective_profile"],
        "spec_score": judged(result, "spec", "score"),
        "review_score": judged(result, "review", "score"),
        "judge_cost_usd": round(judge_cost, 6),
        "run_id": result["run_id"],
        "error": None,
    }


def error_row(case: JSONDict, agent: str, model: str, profile: str, repetition: int, error: str) -> JSONDict:
    return {
        "case": case["id"],
        "agent": agent,
        "model": model,
        "profile": profile,
        "repetition": repetition,
        "passed": False,
        "checks": {},
        "duration_seconds": 0.0,
        "timed_out": False,
        "estimated_cost_usd": 0.0,
        "unpriced_messages": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_creation_tokens": 0,
        "retries": 0,
        "gates": [],
        "effective_profile": None,
        "spec_score": None,
        "review_score": None,
        "judge_cost_usd": 0.0,
        "run_id": None,
        "error": error,
    }


def without_paths(message: str, evals: Path, output: Path) -> str:
    """The message with the local folders replaced by placeholders, since the summary is published."""
    for folder, name in ((output, "<runs>"), (evals.parent, "<repo>"), (Path.home(), "~")):
        for spelling in {str(folder), folder.as_posix()}:
            message = message.replace(spelling, name)
    return message


def mean(values: Iterable[float]) -> float:
    items = list(values)
    return sum(items) / len(items) if items else 0.0


def mean_score(rows: list[JSONDict], field: str) -> float | None:
    """The mean of the judge's scores in ``field``, or ``None`` when no run has one."""
    scores = [row[field] for row in rows if row.get(field) is not None]
    return round(mean(scores), 2) if scores else None


def combination(rows: list[JSONDict]) -> JSONDict:
    """The aggregate of the runs of one agent, model and profile."""
    gates = Counter(gate for row in rows for gate in row["gates"])
    passed = sum(1 for row in rows if row["passed"])
    return {
        "agent": rows[0]["agent"],
        "model": rows[0]["model"],
        "profile": rows[0]["profile"],
        "runs": len(rows),
        "passed": passed,
        "errors": sum(1 for row in rows if row["error"]),
        "success_rate": round(passed / len(rows), 4),
        "total_cost_usd": round(sum(row["estimated_cost_usd"] for row in rows), 6),
        "mean_cost_usd": round(mean(row["estimated_cost_usd"] for row in rows), 6),
        "cost_complete": all(row["unpriced_messages"] == 0 for row in rows),
        "mean_duration_seconds": round(mean(row["duration_seconds"] for row in rows), 1),
        "mean_tokens": round(
            mean(row["input_tokens"] + row["output_tokens"] + row["cache_read_tokens"] for row in rows)
        ),
        "retries": sum(row["retries"] for row in rows),
        "mean_retries": round(mean(row["retries"] for row in rows), 2),
        "timeouts": sum(1 for row in rows if row["timed_out"]),
        "gates": dict(sorted(gates.items())),
        "mean_spec_score": mean_score(rows, "spec_score"),
        "mean_review_score": mean_score(rows, "review_score"),
        "judge_cost_usd": round(sum(row.get("judge_cost_usd") or 0.0 for row in rows), 6),
    }


def key(row: JSONDict) -> tuple[str, str, str]:
    return row["agent"], row["model"], row["profile"]


def summarize(
    rows: list[JSONDict],
    *,
    repeat: int,
    created_at: str | None = None,
    planned: int | None = None,
    max_cost: float | None = None,
) -> JSONDict:
    """The matrix summary: one entry per combination, the result of each case and the runs.

    ``planned`` is how many runs the matrix had to do; fewer rows than that means the cost limit stopped it, and
    ``stopped`` says why.
    """
    if not rows:
        raise CaseError("the matrix ran nothing")
    groups: dict[tuple[str, str, str], list[JSONDict]] = {}
    for row in rows:
        groups.setdefault(key(row), []).append(row)
    case_ids = list(dict.fromkeys(row["case"] for row in rows))
    by_case = []
    for case_id in case_ids:
        results = {}
        for group, items in groups.items():
            mine = [row for row in items if row["case"] == case_id]
            results["/".join(group)] = {
                "passed": sum(1 for row in mine if row["passed"]),
                "runs": len(mine),
                "spec_score": mean_score(mine, "spec_score"),
                "review_score": mean_score(mine, "review_score"),
            }
        by_case.append({"case": case_id, "results": results})
    return {
        "schema_version": 1,
        "created_at": created_at or datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "jotta_version": __version__,
        "repeat": repeat,
        "planned_runs": planned if planned is not None else len(rows),
        "max_cost_usd": max_cost,
        "total_cost_usd": round(spent(rows), 6),
        "stopped": stop_reason(rows, max_cost) if planned is not None and len(rows) < planned else None,
        "agents": sorted({row["agent"] for row in rows}),
        "models": list(dict.fromkeys(row["model"] for row in rows)),
        "profiles": list(dict.fromkeys(row["profile"] for row in rows)),
        "cases": case_ids,
        "combinations": [combination(items) for items in groups.values()],
        "by_case": by_case,
        "runs": rows,
    }


def score(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def money(value: float, complete: bool) -> str:
    return f"${value:.4f}" + ("" if complete else " (partial)")


def markdown(summary: JSONDict) -> str:
    """The summary as Markdown: one table per combination and one per case."""
    lines = [
        f"# Eval results, {summary['created_at'][:10]}",
        "",
        f"Jotta {summary['jotta_version']}, {len(summary['cases'])} cases, {summary['repeat']} run(s) per case "
        "and combination. Costs are estimates from the agents' transcripts and the given prices.",
        "",
    ]
    if summary.get("stopped"):
        message = stop_message(
            summary["stopped"], summary["max_cost_usd"], len(summary["runs"]), summary["planned_runs"]
        )
        lines += [f"The matrix {message}. The runs cost ${summary['total_cost_usd']:.4f}.", ""]
    lines += [
        "| Agent | Model | Profile | Passed | Success | Mean cost | Mean time | Mean tokens | Retries | Gates |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for item in summary["combinations"]:
        gates = ", ".join(f"{name} ({count})" for name, count in item["gates"].items()) or "none"
        lines.append(
            f"| {item['agent']} | {item['model']} | {item['profile']} | {item['passed']}/{item['runs']} | "
            f"{item['success_rate']:.0%} | {money(item['mean_cost_usd'], item['cost_complete'])} | "
            f"{item['mean_duration_seconds']:.0f} s | {item['mean_tokens']} | {item['retries']} | {gates} |"
        )
    groups = [f"{item['model']} {item['profile']}" for item in summary["combinations"]]
    lines += ["", "## By case", "", "| Case | " + " | ".join(groups) + " |", "|---" * (len(groups) + 1) + "|"]
    for entry in summary["by_case"]:
        cells = [f"{value['passed']}/{value['runs']}" for value in entry["results"].values()]
        lines.append(f"| {entry['case']} | " + " | ".join(cells) + " |")
    if any(
        item["mean_spec_score"] is not None or item["mean_review_score"] is not None for item in summary["combinations"]
    ):
        lines += [
            "",
            "## Judge scores",
            "",
            "Mean scores from 1 to 5 under the rubrics in `evals/judges/`; n/a means the run left no "
            "spec or review to judge.",
            "",
        ]
        lines += ["| Case | " + " | ".join(f"{group} spec | {group} review" for group in groups) + " |"]
        lines += ["|---" * (2 * len(groups) + 1) + "|"]
        for entry in summary["by_case"]:
            cells = [
                f"{score(value['spec_score'])} | {score(value['review_score'])}" for value in entry["results"].values()
            ]
            lines.append(f"| {entry['case']} | " + " | ".join(cells) + " |")
    errors = [row for row in summary["runs"] if row["error"]]
    if errors:
        lines += ["", "## Runs that did not start", ""]
        lines += [
            f"- {row['case']} {row['model']} {row['profile']} #{row['repetition']}: {row['error']}" for row in errors
        ]
    return "\n".join(lines) + "\n"


def write_results(summary: JSONDict, results: Path) -> Path:
    """Write ``summary.json`` and ``summary.md`` to a new ``<date>`` folder under ``results`` and return it."""
    date = str(summary["created_at"])[:10]
    folder = results / date
    suffix = 2
    while (folder / "summary.json").exists():
        folder = results / f"{date}-{suffix}"
        suffix += 1
    folder.mkdir(parents=True, exist_ok=True)
    write_json_atomic(folder / "summary.json", summary)
    (folder / "summary.md").write_text(markdown(summary), encoding="utf-8", newline="\n")
    return folder


def stderr(message: str) -> None:
    print(message, file=sys.stderr, flush=True)
