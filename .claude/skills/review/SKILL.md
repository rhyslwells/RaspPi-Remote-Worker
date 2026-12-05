---
name: review
description: Review a change to the Pi remote worker for contract, safety, secrets and fit with existing patterns before committing.
---

# Review

Check the current diff (`git diff`, `git status`) against project standards.

## Checklist

**Safety and secrets (highest priority)**
- [ ] No `credentials.json`, key material, Pi IP or `.raspi-config` content in the diff, docs or log messages
- [ ] Nothing untracked and sensitive about to be staged
- [ ] No command injection: web request values (script name, parameters) are untrusted input. Script names must not be used to build paths or shell commands without validation; no `shell=True` with request data
- [ ] No destructive operations added to `*.sh` without a prompt

**Contract**
- [ ] Task scripts return `(bool, str, str)` on every path
- [ ] Status enum, Log columns, web engine run model and systemd units unchanged, or the change was approved and its knock-on effects listed

**Fit**
- [ ] Follows existing patterns (`sys.path.insert`, logging style)
- [ ] Style per `.claude/CODING_STANDARDS.md`; no emojis in new docs/comments/commit text; no debug leftovers
- [ ] No unrequested dependencies, scaffolding or refactors
- [ ] Shell scripts still LF endings and executable

**Runtime on the Pi**
- [ ] Bounded runtime and memory; will not stall the 10 s poll loop for long
- [ ] Works when started from the repo root under systemd

**Docs**
- [ ] Note anything in `docs/` or `.claude/` that is now stale (for `/docs-capture`)

## Extra passes (only when they apply)

- **UI changes** (`scripts/web/static/`, Dash dashboards in `scripts/grid/`, `scripts/stocks/`, marimo apps): run `/interface-review` on the changed screens. It covers accessibility, layout, typography, colour and motion; use the matching `better-*` skill to fix findings. The main target is a phone, so check small-screen layout and hit areas.
- **Structural changes** (new module, shared `utils/` change, anything that moves code between files): apply the `codebase-design` vocabulary. Flag shallow modules and leaky seams; do not propose refactors outside the diff.
- **Code quality**: for medium or larger changes, or anything touching `utils/`, `web/` or the collectors, run `/thermo-nuclear-code-quality-review` on the diff. It is deliberately harsh and aims at structure, not style. Report its findings, but keep the repo's rules: do not expand scope, and do not break the script contract or the "Ask before changing" list to satisfy it. Its 1000-line and TypeScript-flavoured points apply loosely to this Python codebase.

## Output

```
REVIEW
Safety: ok / issues
Contract: ok / issues
Fit: ok / issues
Runtime: ok / issues
Stale docs: [list]
Result: APPROVE / REQUEST CHANGES
```

Findings should cite `file:line` and say what breaks, ranked by severity. Do not commit or push as part of review.
