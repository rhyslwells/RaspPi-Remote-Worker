---
name: docs-capture
description: Sync documentation (docs/, README, .claude/) with code changes made in the session. Proposes edits and asks before applying.
---

# Docs capture

Bring documentation in line with what was actually implemented. Only update what the change warrants.

## Steps

1. Run `git status` and `git diff --name-only`; recall the session goal.
2. Map changes to docs:

| Change | Update |
|--------|--------|
| New or changed task script | paragraph under "Included scripts" in `docs/scripts.md`; README layout and `.claude/REPOSITORY_STRUCTURE.md` file lists |
| Script contract, how scripts run | `docs/scripts.md` and the README; `.claude/SCRIPT_CONTRACT.md` rules if they change |
| `setup_*.sh`, systemd, `raspi-helper.sh` | `docs/setup.md`; `.claude/DEPLOYMENT.md` only if a rule changes |
| Implemented item from the backlog or review | delete it from `docs/ideas.md` and document it where it belongs (`docs/scripts.md`, `docs/stocks.md`, ...) |
| New dependency | `.claude/CODING_STANDARDS.md`, `.claude/CLAUDE.md` environment section |
| Fixed a "Known inconsistency" | Remove it from `.claude/CLAUDE.md` and `DOCUMENTATION.md` |
| Idea only, not built | `docs/ideas.md` |

3. Show proposed edits (file, what changes, why) and wait for approval before applying.

## Rules

- Docs reflect the implementation, not intentions; mark planned work as planned
- Mermaid for diagrams, no emojis, sentence-case headings
- No secrets or private details (credentials, key IDs, Pi IP)
- Do not edit `.claude/CLAUDE.md` without approval, since it is the instruction file
- Say each thing once: link to the doc that owns it instead of copying
- Use absolute dates, not "today"

## Output

```
DOCS CAPTURE
Proposed: [file - change - reason]
Stale but untouched: [file - issue]
Apply? (yes/no)
```
