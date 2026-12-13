---
description: Install the Jotta harness in this project and let the plugin provide its hooks, agents and skills.
argument-hint: "[--mcp docs|github|browser|all]"
allowed-tools: Bash(jotta --version), Bash(jotta install:*), Bash(jotta doctor)
---

Set up Jotta in the current project.

1. Run `jotta --version`. When the command is missing, stop and tell the user to install the CLI with
   `python -m pip install git+https://github.com/JoaoVictorVM/jotta.git` and run `/jotta:setup` again.
2. Run `jotta install --claude-plugin $ARGUMENTS`. It copies `.jotta/` and `.planning/`, sets `adapters.claude: plugin`
   in `.jotta/config.yaml` and writes only the permission rules to `.claude/`.
3. When the result is `conflict`, list the paths and ask the user before running it again with
   `--force-overwrite --yes`. Never overwrite without that answer.
4. Run `jotta doctor` and report its errors and warnings.
5. Tell the user the harness is active: the plugin's hooks now guard this project, and `.jotta/README.md` explains the
   next steps, starting with the PRD.
