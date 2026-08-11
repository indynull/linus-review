# linus-review

This repository is an Agent Skill: instructions plus optional scripts so a
coding agent can review a patch like a tree owner. The installable unit is
`skills/linus-review/` ([Agent Skills](https://agentskills.io/specification)).
Marketplace files at `.claude-plugin/` and `.grok-plugin/` let Claude Code
and Grok install the same tree as a plugin.

## Check

```bash
just check
```

That runs ruff format + lint, mypy (strict) on the scripts and tests, and
pytest with fail-under 100 on `skills/linus-review/scripts`.

## Scripts

Stdlib only. Agents run them as files (`python3 scripts/search.py …`) from
the skill directory. Tests add that directory to `pythonpath`.

Corpus files under `skills/linus-review/data/` stay local and gitignored.
Do not commit `corpus.sqlite3` or lore clones.

## Non-goals

- Personality simulation
- A packaged lore dump
