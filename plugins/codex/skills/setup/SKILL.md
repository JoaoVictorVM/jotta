---
name: setup
description: Install the Jotta harness in this project and let the Jotta plugin provide its hooks and skills. Use when the user asks to set up, install or enable Jotta, or when a Jotta skill finds no .jotta/ folder.
---

Set up Jotta in the current project.

1. Run `jotta --version`. When the command is missing, stop and tell the user to install the CLI with
   `python -m pip install git+https://github.com/JoaoVictorVM/jotta.git` and ask for this setup again.
2. Run `jotta install --codex-plugin`, adding `--mcp <server>` only when the user asked for one. It copies `.jotta/`
   and `.planning/`, sets `adapters.codex: plugin` in `.jotta/config.yaml` and keeps the rules, custom agents and
   sandbox settings in `.codex/`.
3. When the result is `conflict`, list the paths and ask the user before running it again with
   `--force-overwrite --yes`. Never overwrite without that answer.
4. Run `jotta doctor` and report its errors and warnings.
5. Tell the user to review and trust the Jotta hooks with `/hooks` and to start a new session; Codex runs a plugin
   hook only after it is trusted. `.jotta/README.md` explains the next steps, starting with the PRD.
