# Workflow

## Develop, verify, deploy

1. **Develop locally (Windows).** Edit scripts in `scripts/`. Activate `.venv` (`.venv\Scripts\activate` in PowerShell) or use `uv run`.
2. **Verify without side effects first.**
   - Pure logic (e.g. `find_primes` in `prime_hunter.py`): import and call the function directly
   - Syntax / lint: `python -m py_compile scripts/<file>.py`, `ruff check scripts/`
   - Offline tests: `uv run pytest` (see `tests/`)
   - Run a task script the way the web UI does, with a scratch data folder: `PI_CONTROL_DATA=<temp dir> python scripts/run_script.py prime_hunter --params '{"start": 1, "end": 30}'`. `pulse_monitor` and `test_connection` read the local machine and are safe to run, but their readings are only meaningful on the Pi
3. **Verify in the browser when asked.** `python tools/dev.py control` runs the web UI on localhost. `python scripts/test_connection.py` checks the machine it runs on.
4. **Deploy when asked.** Commit, push, then update the Pi (see [DEPLOYMENT.md](DEPLOYMENT.md)).

## There is no automated test suite

`tests/` holds a small offline pytest suite (`uv run pytest`) for the pure pieces: parameter parsing, script discovery, health thresholds and the shared collector code. Add to it when you change that logic; do not add network tests. Verification means: `uv run pytest`, `py_compile`/ruff, unit-calling pure functions, and when authorised, running against the Pi. State clearly which of these you did and which you could not do.

## Skills in the workflow

Default stays implement-first: small changes go straight to `/implement`. The extra skills are opt-in by situation.

| Stage | Skill | Use when |
|---|---|---|
| Before scoping | `/grill-me` | High-risk, medium or larger, or vague changes |
| Before scoping | `/brainstorming` | A goal too vague to scope (such as the stocks champion work in [OBJECTIVE.md](../OBJECTIVE.md)): it turns it into a spec. Its spec then goes through `/scope`, which stays the gate |
| Scope | `/scope` | Any non-trivial change |
| Plan | `/writing-plans`, then `/executing-plans` | Multi-step work that spans sessions or needs human review between batches. Small changes skip this and go straight to `/implement` |
| Build | `/implement` | Always |
| Debug | `/systematic-debugging` | Any bug, failing test or unexpected behaviour, before proposing a fix (a failed Pi run, a collector error, a wrong forecast) |
| UI build | `better-ui`, `better-layout`, `better-typography`, `better-colors`, `better-motion`, `better-accessibility` | Editing the web UI or dashboards; pick the one that matches the detail |
| Verify | `/test`, plus `/verification-before-completion` | `/test` always; the second before saying anything is done, fixed or passing: run the check and read its output first |
| Review | `/review` (calls `/interface-review` for UI, `codebase-design` for structure, `/thermo-nuclear-code-quality-review` for code quality) | Before committing |
| Periodic | `/improve-codebase-architecture` | Between features, not mid-change; point it at a hot spot such as `scripts/stocks/` or `scripts/web/`. Its report goes to the temp folder, and any refactor it proposes goes through `/scope` |
| After | `/docs-capture` | Docs may be stale |

## Changing scope

- Prefer adding a script over modifying the web engine, or `run_script.py`.
- Changes to the items under "Ask before changing" in [CLAUDE.md](CLAUDE.md) get a short proposal first.
- A change to the script contract affects every script: list what else must change.

## Versioning

The version is `pyproject.toml` `version`; history is `CHANGELOG.md`; the rules and steps are in `docs/scripts.md#versioning`. The user wants it incremented whenever a change is going to be pushed to the Pi.

- When finishing a change that is meant to be committed or pushed (anything beyond a trivial docs typo), propose the bump level (patch: fix/tweak; minor: new script, new web UI or collector behaviour, or anything needing a restart) and apply it together with a `CHANGELOG.md` entry.
- Bump with `uv version --bump patch|minor|major --no-sync`, which updates `pyproject.toml` and `uv.lock` together (`--dry-run` previews). If `version` is ever edited by hand, run `uv lock`. `uv.lock` records the project version and `git_pull_update.py` runs `uv sync --locked`, so a stale lock makes the Pi update fail.
- The README header also states the version; update it in the same commit.
- Commit and push only when asked; the bump itself is part of the change, not a separate step.

## Git

- Branch is `main`; the Pi pulls `origin main`, so a push is effectively a deploy. Only commit or push when asked.
- Commit messages: plain imperative text, no emojis (matches existing history, e.g. "Refactor setup scripts and remove PowerShell helper").
- Never stage `credentials.json`, `.raspi-config` changes, `.env*`, `logs/`, `.history/`.
