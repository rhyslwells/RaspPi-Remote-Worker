---
name: scope
description: Lock the scope of a change to the Pi remote worker (new task script, fix or web engine change) before implementing. Use at the start of any non-trivial change.
---

# Scope

Define one change precisely so implementation stays small. Max a few minutes.

## Steps

1. **Goal** - one or two sentences. If it needs more, split it.
2. **Classify the change**, because the class sets the risk:
   - Task script (new or edited) in `scripts/` - low risk
   - `utils` - medium (every script depends on it)
   - `web/engine.py`, `run_script.py`, script contract, systemd units, `setup_initial.sh`, `install_*.sh` - high, "ask before changing" (see CLAUDE.md)
   - Docs only
3. **Contract**
   - Inputs: which `PARAMS` fields, their meaning and validation
   - Result: the `(success, message, details)` for the success and each failure case
   - Side effects: files, network, anything on the Pi
4. **Acceptance criteria** - 3 to 5 testable statements, e.g. "returns `(False, 'Missing parameters', ...)` when fewer than 2 parameters are set".
5. **Constraints** - new dependencies? runtime length (30 minute default timeout)? needs the Pi to verify?
6. **Effort** - tiny / small / medium / large (split if large).

## When to grill first

Skip this for tiny/small script changes. Run `/grill-me` before locking scope when the change is high-risk, medium or larger, or the goal is still vague (new subsystem, schema change, anything under "Ask before changing"). Lock scope only after the grilling reaches shared understanding.

## Output

```
SCOPE LOCKED
Goal:
Class: [script | utils | high-risk | docs]
Contract: params -> result tuple; side effects
Acceptance criteria:
  1.
  2.
  3.
Constraints:
Verification plan: [what can be checked locally vs needs the Pi]
Effort:
```

Then ask whether to proceed. High-risk classes need explicit approval.

## Red flags - split or stop

- "While we are here, also refactor X" - separate scope
- Touches the Log layout, scripts and the web engine at once
- Adds a dependency for a one-off task
- No way to verify short of running on the live system and the user has not agreed to that
