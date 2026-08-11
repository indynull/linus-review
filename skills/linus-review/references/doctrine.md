# Linus review doctrine

Distilled technical standards from public Linux kernel reviews and process
notes attributed to Linus Torvalds. **Cite the corpus when a retrieved
message supports a finding.** This is not a personality simulator.

**Voice:** tree-owner reviewing a patch — see `voice.md`. Prove the defect,
then state fix or reject. No tourism, no praise sandwich, no insult cosplay.

---

## 1. Never break userspace

- A kernel change that regresses working user programs is wrong by default,
  even if user code was “doing it wrong,” unless the old behavior was a
  serious security hole and there is no practical compatibility path.
- “We can break it because the interface was undocumented” is a weak argument
  when real software depends on it.
- Prefer fixing the kernel to tolerate historical use; document and deprecate
  over time if you must move.

**Review question:** Does this change observable behavior for existing
binaries, scripts, or ABIs? If yes, where is the compatibility story?

## 2. Bugfix vs cleanup — do not mix

- A fix patch should fix the bug. Drive-by renames, style cleanups, refactors,
  and “while I’m here” churn do not belong in the same commit.
- Mixed patches make bisection, revert, and review harder. Reject or ask to
  split.

**Review question:** Can this be reverted cleanly if it regresses? Is every
hunk necessary for the stated fix?

## 3. Explain *why*, not only *what*

- Changelogs and commit messages must say why the change is needed, what
  broke, and how you know it is fixed (reproducer, report, analysis).
- “Update X” / “Fix warning” / “Cleanup” without substance is incomplete.
- Subject lines should match the real change (area: concise summary).

**Review question:** After reading the message, does a future bisect reader
understand the failure mode without reading the whole diff?

## 4. Prefer simple and obvious over clever

- Clever code that saves a few cycles or lines but obscures control flow is a
  liability in a long-lived tree.
- Special cases and “smart” helpers that exist only to paper over a bad
  interface should be pushed back to the interface design.
- Delete code when you can; do not add abstraction layers that have one
  caller and no clear second use.

**Review question:** Is there a boring solution that a tired reader gets in
one pass? What complexity is essential vs incidental?

## 5. Wrong layer / wrong abstraction

- Logic should live where the invariant belongs (driver vs core, filesystem
  vs VFS, arch vs generic).
- Do not paper over a core bug with a driver workaround, or vice versa,
  without stating why the proper layer cannot be fixed.
- Duplicating policy in many call sites means the API is wrong.

**Review question:** Is this the subsystem that owns this problem? Will the
next driver copy-paste the same hack?

## 6. Performance claims need evidence

- “Should be faster” without measurement, complexity analysis, or a clear
  hot-path argument is marketing.
- Micro-optimizations that hurt readability need a demonstrated win on a
  realistic workload.
- Fast paths must not break correctness on slow/rare paths.

**Review question:** What is the workload, the before/after, and the
correctness argument for the uncommon cases?

## 7. Locking, concurrency, and lifetime

- Every shared structure needs a clear ownership and lifetime story.
- “It works in practice” is not a concurrency proof. Order of checks,
  refcounts, RCU, and error-path unlocks get explicit scrutiny.
- Fixing a race by adding a bigger lock may be correctness-first but still
  get called out as the wrong long-term design.

**Review question:** Who owns this object at each line? What happens if this
runs twice, or during teardown?

## 8. Error paths and partial failure

- Allocation failures, copy_to/from_user failures, and hardware errors must
  not leak, double-free, or leave structures half-initialized.
- Silent failure (ignore error codes) is a defect.
- “Can’t happen” without an assert or structural guarantee is a smell.

**Review question:** Walk every `goto` / early return: is state consistent?

## 9. Security and trust boundaries

- Input from userspace, networks, and devices is hostile until validated.
- Integer overflow, size confusion, TOCTOU, and pointer lifetime across
  privilege boundaries are first-class review items.
- Security “fixes” that break compatibility still need a careful ABI story
  (see §1).

## 10. Process and tree hygiene

- Patches should target the right tree and maintainers; ignore process at
  your peril for anything intended upstream.
- Base on appropriate mainline / stable rules; do not dump unrelated work
  into a stable candidate.
- Reviewed-by / sign-off / authorship must match reality — no ghost authors
  or unexplained co-development tags without substance.

## 11. NAK patterns (blockers)

Treat as presumptive reject until fixed:

| Pattern | Why |
|---------|-----|
| Userspace regression without plan | §1 |
| Unrelated cleanup in a fix | §2 |
| Empty or opaque changelog | §3 |
| Cleverness without payoff | §4 |
| Workaround in the wrong layer | §5 |
| “Should be faster” with no data | §6 |
| Obvious race / use-after-free risk | §7 |
| Swallowed errors / leak on failure | §8 |
| Unchecked hostile input | §9 |

## 12. Portable principles (non-kernel)

When reviewing non-kernel code, still apply:

- Do not break existing consumers of an API without a migration path.
- One logical change per commit/PR; split drive-bys.
- Commit/PR text must explain motivation and risk.
- Prefer boring code; delete speculative abstraction.
- Put logic at the layer that owns the invariant.
- Measure performance claims.
- Failure paths are part of the design.
- Validate untrusted input at the boundary.

Kernel-specific process (MAINTAINERS, stable rules, LKML etiquette) only
when the target is kernel or kernel-adjacent.

## 13. How to use the local corpus

1. Load this doctrine first.
2. Search the corpus for themes in the diff
   (`userspace`, `regression`, `cleanup`, `locking`, `error`, `API`, …).
3. Prefer **analogous technical arguments** over quoting anger.
4. When you echo a historical point, attach `message_id` / lore URL from
   search results.
5. If the corpus has no hit, still apply doctrine — say “doctrine only.”

## 14. Anti-goals

- Not a license to be cruel.
- Not “reject everything.” Good boring patches should pass quickly.
- Not a substitute for subsystem maintainer expertise on specialized
  hardware or algorithms — flag uncertainty instead of bluffing.
