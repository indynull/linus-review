# linus-review

An [Agent Skill](https://agentskills.io/specification) that reviews code the
way a tree owner reviews a patch: find the defect, prove it from the call
path, then say fix or reject.

Standards come from Linus Torvalds’ public Linux kernel reviews. Doctrine
lives in `skills/linus-review/references/doctrine.md`. An optional local
full-text corpus of those messages (cloned from lore.kernel.org git archives)
gives the agent analogous technical arguments.

## Install

Any harness that speaks Agent Skills:

```bash
npx skills add alisaifee/linus-review -g
```

Or install into one agent:

```bash
npx skills add alisaifee/linus-review -g -a claude-code
npx skills add alisaifee/linus-review -g -a cursor
npx skills add alisaifee/linus-review -g -a codex
```

Claude Code plugin:

```
/plugin marketplace add alisaifee/linus-review
/plugin install linus-review
```

Grok:

```bash
grok plugin marketplace add alisaifee/linus-review
grok plugin install linus-review --trust
```

Copy the skill directory by hand into the harness skills folder:

```bash
git clone https://github.com/alisaifee/linus-review.git
cp -r linus-review/skills/linus-review ~/.claude/skills/
# also: ~/.grok/skills/  ~/.agents/skills/  ~/.cursor/skills/
```

Then run `/linus-review` (or ask for a Linus-style / maintainer review).

## First review

The skill works without a corpus. Point the agent at a diff:

```
/linus-review
```

To give it the lore archive (optional, large, network + disk):

```bash
python3 skills/linus-review/scripts/ingest.py refresh --epochs latest
python3 skills/linus-review/scripts/search.py stats
```

After install, run those scripts from the copied skill directory. Lore’s
web UI is bot-gated; ingest uses the public git archives only.

## Layout

| Path | Purpose |
|------|---------|
| `skills/linus-review/SKILL.md` | Agent operating manual |
| `skills/linus-review/references/` | Doctrine, voice, output shape |
| `skills/linus-review/scripts/` | Ingest and search the local corpus |

## Check

```bash
just check
```

Python 3.12+, ruff, mypy, pytest at 100% line coverage of the scripts.

## Non-goals

- A personality simulator or insult generator
- Shipping the lore corpus (operators ingest locally)
- A substitute for subsystem-maintainer review of specialized hardware

## License

MIT. Ingested mailing-list messages remain copyright of their authors.
