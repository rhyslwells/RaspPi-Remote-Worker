# Documentation Policy

Docs reflect the implementation, stay concise, and say each thing once.

## Where to document

| Location | Contents (one home each) |
|----------|--------------------------|
| `README.md` | Overview, how it works, status table, quick start, layout, doc index |
| `docs/setup.md` | Pi setup, install, service commands, helper script, troubleshooting |
| `docs/scripts.md` | How scripts run, the script template, included scripts, versioning |
| `docs/faq.md` | Short answers to recurring questions; link to the owning doc instead of repeating it. Add a Q&A when the user asks something that was already answered |
| `docs/ideas.md` | Every idea not yet built (scripts, web UI, energy, stocks), marked as ideas; delete an entry once built |
| `docs/stocks.md`, `docs/models.md`, `docs/notebooks.md` | Stocks pipeline; one section per model; the marimo notebooks (the stocks explainers live there, not in the docs) |
| `docs/knowledge/` | General reference notes unrelated to the code path |
| Code comments | Non-obvious WHY only |
| `.claude/` | Rules and gotchas for Claude; link to the docs above instead of copying them |

## Rules

- Do not write documentation unless the change warrants it. A new script gets a short paragraph in `docs/scripts.md`, not a new file.
- Before adding text, check whether it already exists elsewhere; link instead of repeating.
- Mark planned work as planned, and keep it in `docs/ideas.md`, not in the doc for the feature.
- Mermaid for diagrams; no emojis; sentence-case headings.
- No secrets or private details: no credentials, key IDs, passwords, Wi-Fi names, account emails, or the Pi's IP or login name. Use `<pi-ip>` and `<pi-user>`.
- `docs/notes.md` is gitignored scratch and may hold private details; never copy from it.
