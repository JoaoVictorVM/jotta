# 0005: Run the evals with a small runner of our own

- Status: Accepted
- Date: 2026-11-28

## Context

The evals have to run a real coding agent, Claude Code or Codex, on a fixture with Jotta installed. The agent works unattended in an isolated container, and the run gives a JSON result that later steps compare across profiles and models. Each result needs four things:

- the behavior and process verifiers in `evals/verifiers/`;
- the tokens read by the transcript parser in `jotta.telemetry`;
- the Jotta state the run left behind;
- the fact that the agent never saw the reference solutions.

Two existing tools came close:

- **Inspect** from the UK AI Security Institute, with its `inspect_swe` package, which runs Claude Code and Codex as agents inside Docker sandboxes.
- **promptfoo**, whose Claude Agent SDK and Codex SDK providers run the agent in a working folder and check the result with assertions.

The Jotta runtime has a rule against third-party dependencies, and the evals already have their own case format, verifiers and usage parser.

## Decision

`jotta eval run` is a small runner in `jotta.evals.runner` that uses only the standard library and the `docker` command line. It copies the fixture and installs Jotta on the host. Then it runs the agent's own command line in a container built from `evals/docker/Dockerfile`. The container mounts only the run's workspace and the agent's home, so the transcripts stay on the host for the usage parser. The build context holds only the Jotta package.

## Alternatives

- **Inspect with `inspect_swe`.** It has the strongest sandboxing and a log viewer. The cost is two things:
  - It adds `inspect-ai` and `inspect-swe` as dependencies.
  - It sends the agent's model calls through its own bridge, so the run no longer measures the agent as a user runs it, with its own provider and transcripts.

  Our verifiers would have to be rewritten as Inspect scorers.
- **promptfoo.** It is a Node.js tool built around prompts and assertions. Its coding agent providers run on the host through the SDKs, so isolating a run needs extra setup, and our Python verifiers and usage parser would run as external scripts. It would add a second runtime to the repository.
- **A shell script.** It is shorter at first, but it cannot reuse the case loader, the verifiers or the usage parser without calling Python anyway, and it is harder to test.

## Consequences

- A run measures the agent exactly as a user runs it, and it reuses the case format, the verifiers and the usage parser with no new dependency.
- The runner is tested with a scripted agent, without Docker or a model.
- We maintain the container setup ourselves: the agents' versions, their credentials and how a run is stopped on timeout.
- We revisit this decision if the evals need several sandbox types, parallel runs on remote machines or a shared viewer for results. Inspect already offers those.
