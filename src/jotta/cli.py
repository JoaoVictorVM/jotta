"""Command line interface for Jotta."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from jotta import __version__
from jotta.adapters.common import MODES as ADAPTER_MODES
from jotta.adapters.mcp import SERVERS as MCP_SERVERS
from jotta.adapters.permissions import PROFILES
from jotta.budget import guard
from jotta.commands import (
    adapter,
    app,
    devcontainer,
    doctor,
    evals,
    gates,
    install,
    learn,
    loop,
    mcp,
    research,
    run,
    scope,
    session,
    status,
    tasks,
    usage,
)
from jotta.core.paths import ProjectNotFoundError, ProjectPaths, find_root
from jotta.hooks import command as hook_command
from jotta.isolation import orca
from jotta.memory import learnings
from jotta.quality import detect, runner
from jotta.routing import router

EXIT_OK = 0
EXIT_USAGE = 2

STAGES = ["planning", "spec", "implementation", "quality", "review"]
MEASUREMENTS = ["actual", "estimated"]

Handler = Callable[[argparse.Namespace, ProjectPaths], int]
if TYPE_CHECKING:
    SubParsers = argparse._SubParsersAction[argparse.ArgumentParser]


def _paths(args: argparse.Namespace) -> ProjectPaths:
    root = Path(args.root) if args.root else find_root(Path.cwd())
    return ProjectPaths(root.resolve())


def _add_usage_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--stage", choices=STAGES)
    parser.add_argument("--input-tokens", type=int, default=0)
    parser.add_argument("--output-tokens", type=int, default=0)
    parser.add_argument("--measurement", choices=MEASUREMENTS, default="estimated")


def _add_lifecycle_commands(subparsers: SubParsers) -> None:
    install_parser = subparsers.add_parser("install", help="Install the harness into a project.")
    install_parser.add_argument("--target", help="project directory; defaults to the current directory")
    install_parser.add_argument("--dry-run", action="store_true", help="show what would change without writing")
    install_parser.add_argument(
        "--force-overwrite", action="store_true", help="overwrite existing harness files after confirmation"
    )
    install_parser.add_argument("--yes", action="store_true", help="confirm overwriting without asking")
    install_parser.add_argument(
        "--no-git-exclude", action="store_true", help="do not add the harness files to .git/info/exclude"
    )
    install_parser.add_argument(
        "--mcp",
        action="append",
        choices=[*MCP_SERVERS, "all"],
        help="add this MCP server to .mcp.json; repeatable (default: ask on a terminal, none otherwise)",
    )
    install_parser.add_argument("--no-mcp", action="store_true", help="add no MCP server and do not ask")
    install_parser.add_argument(
        "--claude-plugin",
        action="store_true",
        help="leave the Claude Code hooks, agents and skills to the Jotta plugin; write only the permission rules",
    )
    install_parser.add_argument(
        "--codex-plugin",
        action="store_true",
        help="leave the Codex hooks and skills to the Jotta plugin; keep the rules, agents and sandbox in .codex/",
    )
    install_parser.set_defaults(handler=lambda args, _paths: install.run(args), needs_project=False)
    subparsers.add_parser("doctor", help="Check the harness installation and configuration.").set_defaults(
        handler=lambda _args, paths: doctor.run(paths)
    )
    status_parser = subparsers.add_parser("status", help="Show the current run, its tokens and cost, and the budget.")
    status_parser.add_argument("--json", action="store_true", help="print the full status as JSON")
    status_parser.set_defaults(handler=lambda args, paths: status.run(paths, args.json))
    subparsers.add_parser("validate-prd", help="Validate the PRD feature table.").set_defaults(
        handler=lambda _args, paths: tasks.validate_prd(paths)
    )
    subparsers.add_parser("sync-tasks", help="Synchronize tasks with the PRD.").set_defaults(
        handler=lambda _args, paths: tasks.sync_tasks(paths)
    )
    subparsers.add_parser("progress", help="Regenerate the progress summary.").set_defaults(
        handler=lambda _args, paths: tasks.progress(paths)
    )

    prepare = subparsers.add_parser("prepare", help="Prepare a task with budget, risk and context gates.")
    prepare.add_argument("task")
    prepare.add_argument("--profile", default="lean")
    prepare.add_argument("--interaction", choices=["supervised", "autonomous"], default="autonomous")
    prepare.add_argument("--destination", choices=["local", "github"], default="local")
    prepare.add_argument("--scope", choices=["product", "next-wave", "feature", "change"], default="feature")
    prepare.add_argument("--role", default="implementer")
    prepare.add_argument(
        "--launch-orca", action="store_true", help="compatibility flag; autonomous GitHub launches by default"
    )
    prepare.add_argument(
        "--defer-worktree", action="store_true", help="prepare only; do not launch the required Orca worktree"
    )
    prepare.add_argument("--agent", default="codex")
    prepare.add_argument("--model")
    prepare.add_argument("--provider", help="routing provider key, for example platform, openai or anthropic")
    prepare.add_argument("--effort")
    prepare.add_argument("--prompt")
    prepare.add_argument(
        "--allow", action="append", metavar="PATH", help="a file, directory or glob the task may edit; repeatable"
    )
    prepare.set_defaults(handler=lambda args, paths: run.prepare(paths, args))

    checkpoint = subparsers.add_parser("checkpoint", help="Record a finished task with its quality evidence.")
    checkpoint.add_argument("--task")
    checkpoint.add_argument("--status", choices=["completed", "in-progress", "blocked", "failed"], default="completed")
    checkpoint.add_argument("--evidence")
    checkpoint.add_argument("--blocker")
    _add_usage_arguments(checkpoint)
    checkpoint.set_defaults(handler=lambda args, paths: run.checkpoint(paths, args))

    finish = subparsers.add_parser("finish", help="Close the current run.")
    finish.add_argument(
        "--status", required=True, choices=["merged", "completed-local", "blocked", "failed", "cancelled"]
    )
    finish.add_argument("--pull-request")
    finish.add_argument("--merge-sha")
    finish.add_argument("--blocker")
    finish.add_argument("--evidence")
    finish.add_argument("--cleanup", action="store_true")
    finish.add_argument("--worktree-clean", action="store_true")
    _add_usage_arguments(finish)
    finish.set_defaults(handler=lambda args, paths: run.finish(paths, args))


def _add_gate_commands(subparsers: SubParsers) -> None:
    gate = subparsers.add_parser("gate", help="Run a deterministic text, staging, branch or commit gate.")
    gate_sub = gate.add_subparsers(dest="gate", required=True, metavar="<gate>")
    gate_sub.add_parser("text", help="Reject forbidden dash characters in tracked text files.").set_defaults(
        handler=lambda _args, paths: gates.gate_text(paths)
    )
    gate_sub.add_parser("staged", help="Reject staged local-only files.").set_defaults(
        handler=lambda _args, paths: gates.gate_staged(paths)
    )
    branch = gate_sub.add_parser("branch", help="Validate a branch name.")
    branch.add_argument("--name")
    branch.set_defaults(handler=lambda args, paths: gates.gate_branch(paths, args.name))
    commit = gate_sub.add_parser("commit", help="Validate a commit message.")
    commit.add_argument("--message", required=True)
    commit.set_defaults(handler=lambda args, _paths: gates.gate_commit(args.message), needs_project=False)


def _add_budget_commands(subparsers: SubParsers) -> None:
    budget = subparsers.add_parser("budget", help="Check and record the execution budget.")
    budget.set_defaults(handler=lambda args, paths: guard.run(paths, args))
    sub = budget.add_subparsers(dest="budget_command", required=True, metavar="<budget-command>")
    check = sub.add_parser("check", help="Evaluate the budget gate.")
    check.add_argument("--checkpoint")
    check.add_argument("--scope", choices=["feature", "wave", "run"], default="run")
    sub.add_parser("status", help="Show the budget evaluation without gating.")
    record = sub.add_parser("record", help="Record usage deltas or provider usage.")
    record.add_argument("--input-tokens", type=int, default=0)
    record.add_argument("--output-tokens", type=int, default=0)
    record.add_argument("--estimated-cost-usd", type=float, default=0.0)
    record.add_argument("--provider-usage-percent", type=float)
    record.add_argument("--provider-usage-unavailable", action="store_true")
    record.add_argument("--source", default="local-estimate")
    reserve = sub.add_parser("reserve", help="Reserve budget before dispatching parallel agents.")
    reserve.add_argument("--id", required=True)
    reserve.add_argument("--scope", choices=["feature", "wave", "run"], default="feature")
    reserve.add_argument("--input-tokens", type=int, default=0)
    reserve.add_argument("--output-tokens", type=int, default=0)
    reserve.add_argument("--estimated-cost-usd", type=float, default=0.0)
    release = sub.add_parser("release", help="Release a reservation.")
    release.add_argument("--id", required=True)
    authorize = sub.add_parser("authorize", help="Authorize continuing past the human gate.")
    authorize.add_argument("--scope", choices=["feature", "wave", "run"], required=True)
    authorize.add_argument("--until-percent", type=float, required=True)
    authorize.add_argument("--reason", required=True)
    sub.add_parser("clear-authorization", help="Remove the current authorization.")


def _add_models_commands(subparsers: SubParsers) -> None:
    models = subparsers.add_parser("models", help="Validate and resolve model routing.")
    models.set_defaults(handler=lambda args, paths: router.run(paths, args))
    sub = models.add_subparsers(dest="models_command", required=True, metavar="<models-command>")
    sub.add_parser("validate", help="Validate the routing configuration.")
    sub.add_parser("list", help="List the task routes.")
    resolve = sub.add_parser("resolve", help="Resolve the model for a task.")
    resolve.add_argument("--task", required=True)
    resolve.add_argument("--provider")


def _add_quality_command(subparsers: SubParsers) -> None:
    quality = subparsers.add_parser("quality", help="Run a computational quality profile.")
    quality.add_argument("profile", nargs="?", default="smoke")
    quality.add_argument("--max-lines", type=int, default=40)
    quality.set_defaults(handler=lambda args, paths: runner.run_profile(paths, args.profile, args.max_lines))
    detect_parser = subparsers.add_parser(
        "detect-stack", help="Detect the project's stack and fill the quality profiles that are still free."
    )
    detect_parser.add_argument("--dry-run", action="store_true", help="show the suggestion without writing")
    detect_parser.add_argument(
        "--maintainability",
        action="store_true",
        help="also fill the optional maintainability profile: coverage, mutation testing and architecture rules",
    )
    detect_parser.set_defaults(handler=lambda args, paths: detect.run(paths, args.dry_run, args.maintainability))


def _add_orca_commands(subparsers: SubParsers) -> None:
    orca_parser = subparsers.add_parser("orca", help="Manage Orca worktrees.")
    orca_parser.set_defaults(handler=lambda args, _paths: orca.run(args), needs_project=False)
    sub = orca_parser.add_subparsers(dest="orca_command", required=True, metavar="<orca-command>")
    sub.add_parser("guide", help="Load the Orca CLI guide.")
    create = sub.add_parser("create", help="Create a worktree with a visible agent session.")
    create.add_argument("--name", required=True)
    create.add_argument("--agent", default="codex")
    create.add_argument("--prompt", required=True)
    create.add_argument("--model")
    create.add_argument("--effort")
    remove = sub.add_parser("cleanup", help="Close terminals and remove a worktree.")
    remove.add_argument("--worktree", required=True)


def _add_scope_commands(subparsers: SubParsers) -> None:
    scope_parser = subparsers.add_parser("scope", help="Show or widen the files the active task may edit.")
    scope_parser.set_defaults(handler=lambda args, paths: scope.run(paths, args))
    sub = scope_parser.add_subparsers(dest="scope_command", required=True, metavar="<scope-command>")
    sub.add_parser("show", help="Show the allowed paths of the active task.")
    allow = sub.add_parser("allow", help="Allow the active task to edit more paths. Only a person may run it.")
    allow.add_argument("paths", nargs="+", metavar="PATH")
    allow.add_argument("--reason", required=True)


def _add_session_command(subparsers: SubParsers) -> None:
    session_parser = subparsers.add_parser("session", help="Start a session from a verified project state.")
    session_parser.set_defaults(handler=lambda args, paths: session.run(paths, args))
    sub = session_parser.add_subparsers(dest="session_command", required=True, metavar="<session-command>")
    start = sub.add_parser("start", help="Run the init script and the smoke profile, and read the progress and log.")
    start.add_argument("--skip-init", action="store_true", help="do not run the init script")
    start.add_argument(
        "--timeout", type=float, default=session.INIT_TIMEOUT, help="seconds before the init script is stopped"
    )
    start.add_argument("--format", choices=["json", "markdown"], default="json")


def _add_research_command(subparsers: SubParsers) -> None:
    research_parser = subparsers.add_parser("research", help="Check the research a lean spec reads before it starts.")
    research_parser.set_defaults(handler=lambda args, paths: research.run(paths, args))
    sub = research_parser.add_subparsers(dest="research_command", required=True, metavar="<research-command>")
    check = sub.add_parser("check", help="Validate .planning/research/<feature>.md: sections, references and size.")
    check.add_argument("task", help="the feature id, such as F01")


def _add_app_command(subparsers: SubParsers) -> None:
    app_parser = subparsers.add_parser("app", help="Run the app of a checkout on its own port for QA.")
    app_parser.set_defaults(handler=lambda args, paths: app.run(paths, args))
    sub = app_parser.add_subparsers(dest="app_command", required=True, metavar="<app-command>")
    start = sub.add_parser("start", help="Start app.start from config.yaml on a free port and wait until it answers.")
    start.add_argument("--name", help="the app's name, such as the task; defaults to the checkout folder or main")
    start.add_argument("--cwd", help="the checkout to serve, such as a worktree (default: the project root)")
    sub.add_parser("status", help="List the running apps with their URLs.")
    logs = sub.add_parser("logs", help="Show the error lines, or else the last lines, of an app's log.")
    logs.add_argument("name", help="the app's name")
    logs.add_argument("--lines", type=int, default=40, help="lines to show at most (default: 40)")
    stop = sub.add_parser("stop", help="Stop an app, or every app with --all.")
    stop.add_argument("name", nargs="?", help="the app's name")
    stop.add_argument("--all", action="store_true", help="stop every registered app")


def _add_devcontainer_command(subparsers: SubParsers) -> None:
    parser = subparsers.add_parser("devcontainer", help="Write and check the reference container for autonomous runs.")
    parser.set_defaults(handler=lambda args, paths: devcontainer.run(paths, args))
    sub = parser.add_subparsers(dest="devcontainer_command", required=True, metavar="<devcontainer-command>")
    init = sub.add_parser("init", help="Write .devcontainer/ with the reference container.")
    init.add_argument(
        "--network", choices=["open", "restricted"], default="open", help="restricted allows only listed hosts"
    )
    init.add_argument("--force", action="store_true", help="replace existing .devcontainer files")
    sub.add_parser("check", help="Check .devcontainer/devcontainer.json against the container's trust model.")


def _add_learn_command(subparsers: SubParsers) -> None:
    parser = subparsers.add_parser("learn", help="Review the learnings Jotta proposes from failures and corrections.")
    parser.set_defaults(handler=lambda args, paths: learn.run(paths, args))
    sub = parser.add_subparsers(dest="learn_command", required=True, metavar="<learn-command>")
    listing = sub.add_parser("list", help="List the proposals waiting for review.")
    listing.add_argument("--all", action="store_true", help="include confirmed and rejected proposals")
    listing.add_argument(
        "--global", dest="global_", action="store_true", help="list the learnings in ~/.jotta/learnings.md instead"
    )
    scan = sub.add_parser("scan", help="Propose learnings from the new hook blocks, failures, retries and corrections.")
    scan.add_argument("--transcript", help="a session transcript to read user corrections from")
    propose = sub.add_parser("propose", help="Propose a learning by hand; it waits for approval.")
    propose.add_argument("--title", required=True)
    propose.add_argument("--learning", required=True)
    propose.add_argument("--scope", choices=learnings.SCOPES, default="project")
    propose.add_argument("--evidence", required=True, help="a path, command or reference that supports it")
    approve = sub.add_parser("approve", help="Confirm a proposal and write it to .jotta/memory/learnings.md.")
    approve.add_argument("id")
    approve.add_argument("--title", help="replace the proposed title")
    approve.add_argument("--learning", help="replace the proposed text")
    approve.add_argument("--scope", choices=learnings.SCOPES, help="replace the proposed scope")
    approve.add_argument("--applies-to", help="where it influences decisions")
    approve.add_argument(
        "--global", dest="global_", action="store_true", help="write it to ~/.jotta/learnings.md for every project"
    )
    approve.add_argument("--tags", help="comma-separated words a task must mention to receive a global learning")
    reject = sub.add_parser("reject", help="Reject a proposal; later scans do not reopen it.")
    reject.add_argument("id")
    reject.add_argument("--reason")


def _add_mcp_command(subparsers: SubParsers) -> None:
    mcp_parser = subparsers.add_parser("mcp", help="Add the optional MCP servers to .mcp.json.")
    mcp_parser.set_defaults(handler=lambda args, paths: mcp.run(paths, args))
    sub = mcp_parser.add_subparsers(dest="mcp_command", required=True, metavar="<mcp-command>")
    add = sub.add_parser("add", help="Add servers to .mcp.json, keeping the ones already there.")
    add.add_argument("servers", nargs="+", choices=[*MCP_SERVERS, "all"], help="docs, github, browser or all")
    add.add_argument("--no-git-exclude", action="store_true", help="do not add a new .mcp.json to .git/info/exclude")
    sub.add_parser("list", help="List the servers in .mcp.json and which offered ones are configured.")


def _add_loop_command(subparsers: SubParsers) -> None:
    loop_parser = subparsers.add_parser(
        "loop", help="Work through the ready tasks, launching the agent unattended once per attempt."
    )
    loop_parser.add_argument("--agent", choices=loop.AGENTS, default="claude")
    loop_parser.add_argument("--model", help="model for every attempt; defaults to the route prepare resolves")
    loop_parser.add_argument("--profile", help="execution profile; defaults to defaults.execution_profile")
    loop_parser.add_argument(
        "--retries", type=int, help="retries of a failed task; defaults to orchestration.implementation_retries"
    )
    loop_parser.add_argument("--gate", help="quality profile run after each attempt; defaults to the completion one")
    loop_parser.add_argument(
        "--timeout", type=float, default=loop.DEFAULT_TIMEOUT, help="seconds before an attempt is stopped"
    )
    loop_parser.add_argument("--max-tasks", type=int, help="stop after completing this many tasks")
    loop_parser.add_argument("--wave", type=int, help="work only on this wave, then check it with full and final QA")
    loop_parser.add_argument("--max-iterations", type=int, help="stop after launching the agent this many times")
    loop_parser.add_argument("--no-final-qa", action="store_true", help="skip the final QA review at the end")
    loop_parser.add_argument("--skip-init", action="store_true", help="do not run the init script at the start")
    loop_parser.add_argument(
        "--agent-arg",
        action="append",
        default=[],
        metavar="ARG",
        help="extra argument for the agent command; write --agent-arg=--flag for one that starts with a dash",
    )
    loop_parser.set_defaults(handler=lambda args, paths: loop.run(paths, args))


def _add_usage_command(subparsers: SubParsers) -> None:
    usage_parser = subparsers.add_parser(
        "usage", help="Measure tokens and cost from the local Claude Code and Codex session transcripts."
    )
    usage_parser.add_argument("--agent", choices=["claude", "codex"], action="append", help="only this agent")
    usage_parser.add_argument(
        "--transcript", action="append", type=Path, metavar="PATH", help="read this transcript instead of searching"
    )
    usage_parser.add_argument("--since", help="only usage at or after this ISO 8601 time")
    usage_parser.add_argument(
        "--session", action="append", default=[], metavar="ID=TASK", help="assign every message of a session to a task"
    )
    usage_parser.set_defaults(handler=lambda args, paths: usage.run(paths, args))
    export = subparsers.add_parser(
        "export-trace", help="Export a run's measured usage as an OpenTelemetry trace over OTLP/HTTP."
    )
    export.add_argument("--run", dest="run_id", help="run id; defaults to the current run")
    export.add_argument("--dry-run", action="store_true", help="print the OTLP payload without sending it")
    export.set_defaults(handler=lambda args, paths: usage.export_trace(paths, args.run_id, args.dry_run))


def _add_eval_command(subparsers: SubParsers) -> None:
    eval_parser = subparsers.add_parser("eval", help="Run the eval cases of the Jotta repository against an agent.")
    sub = eval_parser.add_subparsers(dest="eval_command", metavar="<eval-command>", required=True)
    run_parser = sub.add_parser("run", help="Run one case end to end in Docker and write its result as JSON.")
    run_parser.add_argument("--case", required=True, help="case id from evals/cases/")
    run_parser.add_argument("--profile", choices=PROFILES, default="lean")
    run_parser.add_argument("--model", required=True, help="model passed to the agent, such as claude-sonnet-5-5")
    run_parser.add_argument("--agent", choices=["claude", "codex"], default="claude")
    run_parser.add_argument(
        "--research", choices=["auto", "off"], default="auto", help="planning.research in the workspace (default: auto)"
    )
    run_parser.add_argument("--evals", default="evals", help="the evals folder of a Jotta checkout (default: ./evals)")
    run_parser.add_argument("--output", help="folder for the run folders (default: ~/.jotta/eval-runs)")
    run_parser.add_argument("--timeout", type=float, default=1800.0, help="seconds before the agent is stopped")
    run_parser.add_argument("--pricing", help="a pricing.json with the model prices used to estimate the cost")
    run_parser.add_argument("--image", help="use this Docker image instead of building evals/docker/Dockerfile")
    run_parser.add_argument("--judge-model", help="score the spec and the review with this model (default: no judge)")
    run_parser.add_argument(
        "--judge-agent", choices=["claude", "codex"], default="claude", help="the CLI the judge runs in"
    )
    run_parser.set_defaults(handler=lambda args, _paths: evals.run(args), needs_project=False)
    matrix = sub.add_parser("matrix", help="Run the cases for each profile and model and write evals/results/<date>/.")
    matrix.add_argument("--model", action="append", required=True, help="a model to compare; repeatable")
    matrix.add_argument(
        "--profile",
        action="append",
        choices=PROFILES,
        help="a profile to compare; repeatable (default: lean and strict)",
    )
    matrix.add_argument(
        "--research",
        action="append",
        choices=["auto", "off"],
        help="a research mode to compare; repeatable, so auto and off show the phase's effect (default: auto)",
    )
    matrix.add_argument("--case", action="append", help="run only this case; repeatable (default: every case)")
    matrix.add_argument("--repeat", type=int, default=1, help="runs per case and combination (default: 1)")
    matrix.add_argument("--agent", choices=["claude", "codex"], default="claude")
    matrix.add_argument("--evals", default="evals", help="the evals folder of a Jotta checkout (default: ./evals)")
    matrix.add_argument("--output", help="folder for the run folders (default: ~/.jotta/eval-runs)")
    matrix.add_argument("--results", help="folder for the dated summaries (default: <evals>/results)")
    matrix.add_argument("--timeout", type=float, default=1800.0, help="seconds before each agent run is stopped")
    matrix.add_argument("--pricing", help="a pricing.json with the model prices used to estimate the cost")
    matrix.add_argument(
        "--max-cost",
        type=float,
        help="start no new run once the runs have cost this many dollars; needs --pricing (default: no limit)",
    )
    matrix.add_argument("--image", help="use this Docker image instead of building evals/docker/Dockerfile")
    matrix.add_argument("--judge-model", help="score the spec and the review with this model (default: no judge)")
    matrix.add_argument(
        "--judge-agent", choices=["claude", "codex"], default="claude", help="the CLI the judge runs in"
    )
    matrix.set_defaults(handler=lambda args, _paths: evals.matrix(args), needs_project=False)
    harness = sub.add_parser("harness", help="Run the executable harness cases in evals/harness/ without an agent.")
    harness.add_argument("--case", action="append", help="run only this case number, such as 018; repeatable")
    harness.add_argument("--evals", default="evals", help="the evals folder of a Jotta checkout (default: ./evals)")
    harness.set_defaults(handler=lambda args, _paths: evals.harness(args), needs_project=False)
    risk = sub.add_parser("risk", help="Measure the risk classifier against the labeled dataset in evals/datasets/.")
    risk.add_argument("--dataset", help="a JSONL dataset (default: <evals>/datasets/risk-classifier.jsonl)")
    risk.add_argument("--evals", default="evals", help="the evals folder of a Jotta checkout (default: ./evals)")
    risk.add_argument("--markdown", action="store_true", help="print a markdown table instead of JSON")
    risk.set_defaults(handler=lambda args, _paths: evals.risk(args), needs_project=False)
    calibrate = sub.add_parser("calibrate", help="Score the hand-labeled examples in evals/judges/calibration/.")
    calibrate.add_argument("--judge-model", required=True, help="the model that judges, such as claude-sonnet-5-5")
    calibrate.add_argument("--judge-agent", choices=["claude", "codex"], default="claude")
    calibrate.add_argument("--example", action="append", help="score only this example id; repeatable")
    calibrate.add_argument("--evals", default="evals", help="the evals folder of a Jotta checkout (default: ./evals)")
    calibrate.add_argument("--output", help="folder for the judge's files (default: ~/.jotta/eval-runs)")
    calibrate.add_argument("--image", help="use this Docker image instead of building evals/docker/Dockerfile")
    calibrate.set_defaults(handler=lambda args, _paths: evals.calibrate(args), needs_project=False)


def _add_adapter_command(subparsers: SubParsers) -> None:
    adapter_parser = subparsers.add_parser("adapter", help="Generate the native configuration of a coding agent.")
    adapter_parser.add_argument("agent", choices=sorted(adapter.PLANNERS))
    adapter_parser.add_argument("--dry-run", action="store_true", help="show what would change without writing")
    adapter_parser.add_argument(
        "--profile", choices=PROFILES, help="the execution profile whose permissions to generate"
    )
    adapter_parser.add_argument(
        "--mode",
        choices=ADAPTER_MODES,
        help="claude and codex: write the hooks and skills to the project (project) or leave them to the plugin",
    )
    adapter_parser.set_defaults(handler=lambda args, paths: adapter.run(paths, args))


def _add_hook_command(subparsers: SubParsers) -> None:
    hook = subparsers.add_parser("hook", help="Answer an agent hook event read from stdin.")
    hook.add_argument("event", choices=hook_command.EVENTS)
    hook.add_argument("--agent", choices=hook_command.AGENTS, default="claude", help="the hook protocol to answer in")
    hook.add_argument(
        "--plugin",
        action="store_true",
        help="called by the agent's plugin; answer only in a project in plugin mode",
    )
    hook.set_defaults(handler=lambda args, _paths: hook_command.run(args), needs_project=False)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jotta",
        description="A structured workflow harness for AI-assisted development.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--root", help="project root; defaults to the closest directory containing .jotta/")
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    _add_lifecycle_commands(subparsers)
    _add_gate_commands(subparsers)
    _add_budget_commands(subparsers)
    _add_models_commands(subparsers)
    _add_quality_command(subparsers)
    _add_orca_commands(subparsers)
    _add_scope_commands(subparsers)
    _add_session_command(subparsers)
    _add_loop_command(subparsers)
    _add_research_command(subparsers)
    _add_app_command(subparsers)
    _add_mcp_command(subparsers)
    _add_devcontainer_command(subparsers)
    _add_learn_command(subparsers)
    _add_adapter_command(subparsers)
    _add_usage_command(subparsers)
    _add_eval_command(subparsers)
    _add_hook_command(subparsers)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return EXIT_OK
    handler: Handler = args.handler
    if not getattr(args, "needs_project", True):
        return handler(args, ProjectPaths(Path.cwd()))
    try:
        paths = _paths(args)
    except ProjectNotFoundError as exc:
        print(f"jotta: {exc}", file=sys.stderr)
        return EXIT_USAGE
    return handler(args, paths)
