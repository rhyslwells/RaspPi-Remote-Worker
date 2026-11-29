# Coding Standards

## Python

- Target Python 3.10+ (Pi OS); PEP 8, line length 88 (ruff and black are configured in `pyproject.toml`)
- Type hints and docstrings with Args / Returns, as in `utils/health_metrics.py`
- Meaningful names; comments only for non-obvious WHY
- Functions focused and single-purpose
- Prefer the standard library. Core dependencies are fastapi and uvicorn only; the rest sit in optional extras
- Script return values follow [SCRIPT_CONTRACT.md](SCRIPT_CONTRACT.md)

## Logging and output

- Library code uses `logging` (format `[%(asctime)s] %(levelname)s: %(message)s`, as in `utils/collector_base.py`)
- Existing scripts print emoji status lines to the console. Match the surrounding file when editing it, but do not add emojis to new documentation, commit messages, comments, or identifiers
- No stray debug prints or commented-out code left in scripts
- Never log credential contents, key IDs, or the Pi IP

## Errors

- Validate at the boundaries: web form parameters (declared in `PARAMS`, still guard against missing keys) and anything from the network
- Do not add defensive checks for internal states that cannot occur
- Expected failures return `(False, message, details)`; do not let them raise

## Shell scripts

- Bash, `set -e` in setup scripts, Linux (LF) line endings
- Keep the existing colour-coded echo style and "confirm before proceeding" prompts
- Quote variables; do not add `rm -rf` or destructive operations without a prompt

## Dependencies

- Add to `pyproject.toml` only when required; mention it to the user because the Pi must `uv sync`
- Do not bump `requires-python` or remove unused deps (pandas, numpy, matplotlib) unasked
