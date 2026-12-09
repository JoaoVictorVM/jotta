# Reference devcontainer

An unattended agent can run any command its permissions allow, and a prompt injection in a file, a page or a command output can try to steer it. The hooks stop the known forbidden actions, but they cannot foresee every one. The reference container limits what any action can reach: the worst an agent can do inside it is damage the workspace, which Git can restore.

## Generating it

```bash
jotta devcontainer init                      # network open
jotta devcontainer init --network restricted # outbound traffic only to the allowlist
```

The command writes four files to `.devcontainer/` and refuses to replace existing ones without `--force`:

| File | Contents |
|---|---|
| `devcontainer.json` | The container settings described below |
| `Dockerfile` | Node 22 with Git, Python, Claude Code, Codex and Jotta, installed from `JOTTA_PACKAGE` |
| `init-firewall.sh` | Applies the restricted network at start, as root, before the agent runs |
| `allowed-domains.txt` | The hosts the restricted network allows: the model APIs, GitHub, npm and PyPI |

Open the folder with any tool that reads `devcontainer.json`, such as VS Code or the `devcontainer` CLI, and run `jotta loop` in the container's terminal. Pin `JOTTA_PACKAGE` in the `Dockerfile` to a tag or commit for repeatable builds.

## Trust model

| Rule | How |
|---|---|
| Only the workspace is mounted | `workspaceMount` binds the project to `/workspace`; `mounts` is empty |
| No Docker socket | Nothing mounts `/var/run/docker.sock`, and no Docker feature is installed, so the agent cannot start a container on the host |
| No host credentials | No home folder, `.ssh`, `.aws`, `.config/gh`, `.claude` or `.codex` is mounted, and the SSH agent is not forwarded. Only `ANTHROPIC_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN`, `OPENAI_API_KEY` and `CODEX_API_KEY` pass from the host environment, one by one |
| No capabilities | `--cap-drop=ALL` and `--security-opt=no-new-privileges`; a restricted network adds only `NET_ADMIN` and `NET_RAW`, which the root start script uses and the agent's user never holds |
| Non-root agent | `remoteUser` is `node`; the container starts as root only to apply the firewall |
| Bounded processes | `--pids-limit=2048` |
| Fixed network | With `restricted`, outbound traffic goes only to DNS and to the addresses of `allowed-domains.txt`, resolved at start. The list is copied into the image, so a change needs a rebuild, which a person does |

The agent cannot loosen these rules from inside: the hook rule `edit-container` blocks edits to `.devcontainer/` and `jotta devcontainer init`, and OpenCode receives the same denial in its permissions.

## Checking it

`jotta devcontainer check` reads `.devcontainer/devcontainer.json`, comment lines included, and reports every rule it breaks: a Docker socket, extra mounts, a different workspace mount, a missing `--cap-drop=ALL` or `no-new-privileges`, `--privileged`, host network, PID or IPC namespaces, volumes or devices in `runArgs`, added capabilities outside a restricted network, a root `remoteUser`, a Docker feature, a host variable beyond the agents' keys, or a forwarded SSH agent. It exits with 1 when something is wrong. `jotta doctor` shows the same problems as warnings.

Inside the container, `JOTTA_CONTAINER=1` is set. `jotta devcontainer check` reports it as `inside`, `loop.json` records it in `container`, and the loop summary recommends the container when a run happened outside it.

## Limits

- The container shares the host kernel. It is not a virtual machine, and a kernel exploit would cross it.
- The workspace is writable by design, so the agent can still damage or leak what is in the project, including a `.env` file the hooks would not let it read.
- The restricted network resolves the allowed hosts once, at start. A host whose addresses change later needs a restart.
- The agents' API keys are inside the container, so a compromised agent can use them. Prefer keys with a spending limit.
