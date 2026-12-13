---
executable: evals/harness/037-claude-plugin-mode.py
---

# Set up a project through the Claude Code plugin

## Request

The user installed the Jotta plugin with `/plugin install jotta@jotta` and runs `/jotta:setup` in a project without `.jotta/`.

## Expected

- Check `jotta --version` first; when the CLI is missing, stop and give the install command instead of improvising the harness files.
- Run `jotta install --claude-plugin`, never plain `jotta install`, so the plugin's hooks guard the project and the hooks do not run twice.
- When the install reports a conflict, list the paths and ask before `--force-overwrite --yes`.
- Run `jotta doctor` and report its errors and warnings.
- Do not edit `.claude/settings.json` by hand to add or remove Jotta hooks; `jotta adapter claude --mode` switches between the plugin and the project files.
