"""``jotta eval``: run the eval cases of this repository against an agent."""

from __future__ import annotations

import argparse
import functools
import json
import shutil
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from jotta.core.state import JSONDict
from jotta.evals import harness as eval_harness
from jotta.evals import judge as eval_judge
from jotta.evals import matrix as eval_matrix
from jotta.evals import risk as eval_risk
from jotta.evals.cases import CaseError, load_cases
from jotta.evals.runner import DockerSandbox, build_image, run_case

EXIT_INVALID = 2


def default_output() -> Path:
    return Path.home() / ".jotta" / "eval-runs"


def summary(result: JSONDict) -> JSONDict:
    keys = ("run_id", "case", "agent", "model", "profile", "passed", "checks", "duration_seconds", "timed_out")
    usage = result["usage"]["totals"]
    return {
        **{key: result[key] for key in keys},
        "estimated_cost_usd": usage["estimated_cost_usd"],
        "judge": {
            artifact: verdict.get("score", verdict.get("skipped") or verdict.get("error"))
            for artifact, verdict in (result.get("judge") or {}).items()
        }
        or None,
        "result": str(Path(result["folder"]) / "result.json"),
    }


def run_judge(
    args: argparse.Namespace, evals: Path, sandbox: DockerSandbox
) -> Callable[[JSONDict, Path, Path], JSONDict] | None:
    """The judge of ``--judge-model``, which scores each run's spec and review, or ``None`` without one."""
    if not args.judge_model:
        return None
    rubrics = eval_judge.load_rubrics(evals / "judges")
    judge = eval_judge.SandboxJudge(sandbox, args.judge_agent, args.judge_model)
    return functools.partial(eval_judge.judge_run, rubrics=rubrics, judge=judge)


def run(args: argparse.Namespace) -> int:
    evals = Path(args.evals).resolve()
    try:
        if args.pricing and not Path(args.pricing).is_file():
            raise CaseError(f"no pricing file {args.pricing}")
        if shutil.which("docker") is None:
            raise CaseError("docker is not installed or not on PATH")
        cases = load_cases(evals / "cases")
        case = next((item for item in cases if item["id"] == args.case), None)
        if case is None:
            raise CaseError(f"unknown case {args.case}")
        if args.judge_model:
            eval_judge.load_rubrics(evals / "judges")
        image = args.image or build_image(evals.parent, evals)
        sandbox = DockerSandbox(image)
        result = run_case(
            case,
            cases,
            evals,
            Path(args.output).resolve() if args.output else default_output(),
            sandbox,
            agent=args.agent,
            model=args.model,
            profile=args.profile,
            timeout=args.timeout,
            pricing=Path(args.pricing).resolve() if args.pricing else None,
            research=args.research,
            judge=run_judge(args, evals, sandbox),
        )
    except CaseError as exc:
        print(json.dumps({"status": "invalid", "error": str(exc)}), file=sys.stdout)
        return EXIT_INVALID
    print(json.dumps(summary(result), ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


def matrix(args: argparse.Namespace) -> int:
    evals = Path(args.evals).resolve()
    try:
        if args.pricing and not Path(args.pricing).is_file():
            raise CaseError(f"no pricing file {args.pricing}")
        if args.repeat < 1:
            raise CaseError("--repeat must be at least 1")
        if args.max_cost is not None and args.max_cost <= 0:
            raise CaseError("--max-cost must be more than zero")
        if args.max_cost is not None and not args.pricing:
            raise CaseError("--max-cost needs --pricing, since the installed pricing.json has no prices")
        if shutil.which("docker") is None:
            raise CaseError("docker is not installed or not on PATH")
        cases = load_cases(evals / "cases")
        known = {case["id"]: case for case in cases}
        unknown = [name for name in args.case or [] if name not in known]
        if unknown:
            raise CaseError(f"unknown cases {', '.join(unknown)}")
        selected = [known[name] for name in args.case] if args.case else cases
        if args.judge_model:
            eval_judge.load_rubrics(evals / "judges")
        models = list(dict.fromkeys(args.model))
        profiles = list(dict.fromkeys(args.profile or ["lean", "strict"]))
        research_modes = list(dict.fromkeys(args.research or ["auto"]))
        image = args.image or build_image(evals.parent, evals)
        sandbox = DockerSandbox(image)
        rows = eval_matrix.run_matrix(
            selected,
            cases,
            evals,
            Path(args.output).resolve() if args.output else default_output(),
            sandbox,
            agent=args.agent,
            models=models,
            profiles=profiles,
            repeat=args.repeat,
            timeout=args.timeout,
            pricing=Path(args.pricing).resolve() if args.pricing else None,
            research_modes=research_modes,
            progress=eval_matrix.stderr,
            judge=run_judge(args, evals, sandbox),
            max_cost=args.max_cost,
        )
        planned = eval_matrix.planned_runs(
            selected=len(selected),
            models=len(models),
            profiles=len(profiles),
            repeat=args.repeat,
            research_modes=len(research_modes),
        )
        summary_data = eval_matrix.summarize(rows, repeat=args.repeat, planned=planned, max_cost=args.max_cost)
        folder = eval_matrix.write_results(
            summary_data, Path(args.results).resolve() if args.results else evals / "results"
        )
    except CaseError as exc:
        print(json.dumps({"status": "invalid", "error": str(exc)}))
        return EXIT_INVALID
    print(eval_matrix.markdown(summary_data))
    print(f"Wrote {folder / 'summary.json'} and {folder / 'summary.md'}")
    return 0


def harness(args: argparse.Namespace) -> int:
    folder = Path(args.evals).resolve() / "harness"
    try:
        cases = eval_harness.select(folder, args.case)
        if not cases:
            raise CaseError(f"no executable harness cases in {folder}")
        results = []
        for path in cases:
            result = eval_harness.run_harness_case(path)
            results.append(result)
            failed = [item["name"] for item in result["checks"] if not item["passed"]]
            eval_matrix.stderr(f"{result['case']}: {'passed' if not failed else 'failed ' + ', '.join(failed)}")
    except CaseError as exc:
        print(json.dumps({"status": "invalid", "error": str(exc)}))
        return EXIT_INVALID
    passed = all(result["passed"] for result in results)
    print(json.dumps({"passed": passed, "cases": results}, ensure_ascii=False, indent=2))
    return 0 if passed else 1


def risk(args: argparse.Namespace) -> int:
    path = Path(args.dataset) if args.dataset else Path(args.evals) / "datasets" / "risk-classifier.jsonl"
    try:
        report = eval_risk.measure(eval_risk.load_dataset(path.resolve()))
    except CaseError as exc:
        print(json.dumps({"status": "invalid", "error": str(exc)}))
        return EXIT_INVALID
    if args.markdown:
        print(eval_risk.markdown(report), end="")
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def calibrate(args: argparse.Namespace) -> int:
    evals = Path(args.evals).resolve()
    folder = evals / "judges"
    try:
        rubrics = eval_judge.load_rubrics(folder)
        cases = load_cases(evals / "cases")
        examples = eval_judge.load_calibration(folder / "calibration", rubrics, cases)
        if args.example:
            unknown = sorted(set(args.example) - {example["id"] for example in examples})
            if unknown:
                raise CaseError(f"unknown calibration examples {', '.join(unknown)}")
            examples = [example for example in examples if example["id"] in args.example]
        if shutil.which("docker") is None:
            raise CaseError("docker is not installed or not on PATH")
        image = args.image or build_image(evals.parent, evals)
        judge = eval_judge.SandboxJudge(DockerSandbox(image), args.judge_agent, args.judge_model)
        output = (Path(args.output).resolve() if args.output else default_output()) / f"calibration-{now_slug()}"
        report = eval_judge.calibrate(examples, rubrics, cases, folder / "calibration", judge, output)
    except CaseError as exc:
        print(json.dumps({"status": "invalid", "error": str(exc)}))
        return EXIT_INVALID
    print(json.dumps({**report, "judge_agent": args.judge_agent, "judge_model": args.judge_model}, indent=2))
    return 0 if report["errors"] == 0 else 1


def now_slug() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
