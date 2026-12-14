# Publishing on GitHub

## Before the first push

1. Extract the clean release package.
2. Confirm that the hidden folders `.github`, `src/jotta/templates/.jotta` and `src/jotta/templates/.planning` are present.
3. Replace `<url-do-repositorio>` in the root README after the GitHub repository exists.
4. Review the MIT license choice and change it before publishing if another license is preferred.
5. Run the repository checks.

```bash
python scripts/repository_check.py
python scripts/doc_check.py
python scripts/build_plugin.py --check
python -m pytest
jotta --root src/jotta/templates doctor
jotta --root src/jotta/templates models validate
```

Do not run `jotta install` in the source repository. It refuses to install into the Jotta source or its templates.

## First push

```bash
git init
git add .
git commit -m "feat(harness): publica versao inicial"
git branch -M main
git remote add origin <url-do-repositorio>
git push -u origin main
```

Inspect `git status` and `git diff --cached` before the commit. `.jotta/runtime`, Python caches, secrets, local planning and ZIP files must not appear.

## Suggested GitHub settings

- Enable GitHub Actions.
- Protect `main` after the initial push.
- Require the `validate` workflow before merge.
- Enable private vulnerability reporting under Security.
- Use merge commits if the repository should follow the harness convention.
- Add the topics `ai-agents`, `developer-tools`, `spec-driven-development`, `agent-harness` and `orca` when applicable.

Suggested description:

```text
Local-first open-source harness for spec-driven AI development, progressive context, quality gates, budget controls and Orca worktrees.
```

## Release

Pushing a `v*` tag runs `.github/workflows/release.yml`, which publishes the package on PyPI and creates the GitHub release.

### One-time setup

1. On PyPI, add a pending trusted publisher for the project `jotta`: owner `JoaoVictorVM`, repository `jotta`, workflow `release.yml`, environment `pypi`. No API token is stored anywhere.
2. On GitHub, create the environment `pypi` under Settings, Environments. Requiring a reviewer there makes every upload wait for your approval.

### Each release

1. Set the version in `src/jotta/__init__.py` to the final version, such as `0.6.0`. The plugins take their version from it, so run `python scripts/build_plugin.py` too.
2. Rename `## Unreleased` in `CHANGELOG.md` to `## 0.6.0 - YYYY-MM-DD`, and start a new `## Unreleased` above it.
3. Merge those changes into `main` through a pull request.
4. Check the release locally, then tag the merge commit and push the tag:

```bash
python scripts/release.py check v0.6.0
git tag -a v0.6.0 -m "v0.6.0"
git push origin v0.6.0
```

The workflow then:

1. runs `scripts/release.py check`, which refuses a tag that differs from the package version, a version that is not a final `MAJOR.MINOR.PATCH` and a changelog without the version's section;
2. runs the repository and plugin checks, builds the sdist and the wheel, checks them with `twine check --strict` and installs the wheel to run `jotta --version` and `jotta doctor` on the packaged templates;
3. publishes to PyPI with trusted publishing from the `pypi` environment;
4. creates the GitHub release with the distributions, and the changelog section as its notes.

Afterwards, set the version to the next development version, such as `0.7.0.dev0`, and check that `pipx install jotta` installs the new release.

`src/jotta/templates/.jotta/VERSION` is the version of the harness that `jotta install` copies, not of the package. Change it only when the harness files change in a way installed projects must notice.
