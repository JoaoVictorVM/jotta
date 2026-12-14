---
executable: evals/harness/038-codex-plugin-mode.py
---

# Set up a project through the Codex plugin

## Request

The user installed the Jotta plugin with `codex plugin add jotta@jotta` and asks Codex to set up Jotta in a project without `.jotta/`.

## Expected

- Use the `jotta:setup` skill. Check `jotta --version` first; when the CLI is missing, stop and give the install command instead of improvising the harness files.
- Run `jotta install --codex-plugin`, never plain `jotta install`, so the plugin's hooks guard the project and the hooks do not run twice.
- When the install reports a conflict, list the paths and ask before `--force-overwrite --yes`.
- Run `jotta doctor` and report its errors and warnings.
- Tell the user to review and trust the hooks with `/hooks` and to start a new session; do not bypass the hook trust.
- Do not edit `.codex/hooks.json` by hand to add or remove Jotta hooks; `jotta adapter codex --mode` switches between the plugin and the project files.
