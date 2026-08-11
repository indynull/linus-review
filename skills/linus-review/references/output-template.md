# Output template — linus-review

No preamble. No repo map. No skill meta. See `voice.md`.

```markdown
# Review: <subsystem or change — not path poetry>

**Verdict:** approve | approve-with-nits | rework | reject

<Opening: the main defect in plain technical English. Name the symbols.
Explain the failure path. What correct looks like.>

## Issues
1. **`symbol` / path** — what happens today; why that is wrong; the fix.
2. …

(Omit ## Issues if the opening already covers a single defect.)
```

### Verdicts

| Verdict | Meaning |
|---------|---------|
| **approve** | Correct and boring enough to land |
| **approve-with-nits** | Landable; small real issues only |
| **rework** | Right direction; real defects block land |
| **reject** | Wrong approach or unsafe as written |

### Never print

- Workspace / monorepo / package inventory as “findings”
- Untracked files, branch tourism
- Corpus hit counts / doctrine scoreboards
- Insult stacks without a technical walkthrough
- Praise sandwich / “happy to re-review”
