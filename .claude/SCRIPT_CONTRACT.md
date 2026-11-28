# Script Contract (rules for Claude)

The contract, template and registration steps are in [docs/scripts.md](../docs/scripts.md#writing-a-script). Reference implementations: `scripts/prime_hunter.py` (parameters), `scripts/test_connection.py` (minimal, no parameters). Rules to apply on top:

1. `main()` returns exactly `(bool, str, str)` on every path, including error paths. `None` produces "Script returned invalid format".
2. Return `(False, message, details)` for expected failures; do not raise.
3. Declare parameters in a literal `PARAMS` list; `run_script.py` validates and converts them before `main(params)`. Still guard against missing keys (`params = params or {}`).
4. Keep runtime bounded. A run has a timeout (`TIMEOUT_S`, default 1800 s) and can be stopped, but a hung script ties up its process until then.
5. No `sys.exit()`, no `os.chdir()`.
6. Put `sys.path.insert(0, str(Path(__file__).parent))` before `from utils...` imports.
7. Do not put secrets in `message` or `details`; they are written to a shared Sheet. Keep `details` well under 50,000 characters.
8. New scripts define `main()`; the web UI lists a script only if it has one.
9. Constructing `ControlPanel` hits the live Sheet. Do not do it while verifying unless the user asked. Task scripts normally do not need it; the web UI mirrors the result for them.
10. New dependency: add to `pyproject.toml` (ask first) and tell the user the Pi must `uv sync --locked --extra grid --extra stocks --extra notebooks`.
11. Persist script data with `utils.script_db.connect("<script>")` (stdlib SQLite, `data/<script>.db`), not ad hoc files. A database error must not fail the run: catch it and carry on (see `store_primes` in `prime_hunter.py`). `run_script.py` already records each run's parameters and result in the `runs` table; do not duplicate that.
12. Anything that stops or restarts the service or the Pi must schedule it and return first (see `restart_pi.py`); never do it inline.
13. The service `PATH` is the venv `bin` only: call system tools by absolute path (`/usr/bin/sudo`) or search fallback dirs, as `git_pull_update.py` does. Use `sudo -n` so a missing password fails instead of hanging.
14. Document a new script in `docs/scripts.md` (one short paragraph under "Included scripts"), not in a new file.
15. A new file in `scripts/` that is not a task (a library or a sampler) goes in `scripts/utils/`, or in `NOT_TASK_SCRIPTS` (`utils/params.py`) if it must stay at the top level.
