#!/usr/bin/env python3
"""Prepare retrieval context for a linus-review run from a diff on stdin or file.

Prints doctrine path + suggested FTS queries + top corpus hits for the agent.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from store import DEFAULT_DB, connect, count_messages, init_db, search

SKILL_ROOT = Path(__file__).resolve().parent.parent
DOCTRINE = SKILL_ROOT / "references" / "doctrine.md"

THEME_QUERIES: list[tuple[str, re.Pattern[str], str]] = [
    (
        "userspace/ABI",
        re.compile(
            r"\b(compat|userspace|user-space|uapi|ioctl|syscall|ABI|api_break|"
            r"break(ing)?\s+user)",
            re.I,
        ),
        "userspace OR regression OR ABI OR ioctl OR compat",
    ),
    (
        "cleanup mix",
        re.compile(r"\b(cleanup|clean-up|refactor|rename|whitespace|checkpatch|drive.by)\b", re.I),
        "cleanup OR refactor OR drive-by OR unrelated",
    ),
    (
        "changelog",
        re.compile(r"\b(fix|bug|regress)\b", re.I),
        "changelog OR explain OR why OR commit message",
    ),
    (
        "locking",
        re.compile(r"\b(spin_?lock|mutex|rcu|refcount|atomic|race|deadlock|smp_)\b", re.I),
        "locking OR race OR rcu OR deadlock OR mutex",
    ),
    (
        "memory/lifetime",
        re.compile(r"\b(kfree|use-after-free|uaf|leak|refcount|kref|alloc)\b", re.I),
        "use-after-free OR leak OR lifetime OR free OR refcount",
    ),
    (
        "errors",
        re.compile(r"\b(goto|ERR_PTR|IS_ERR|ENOMEM|error\s*path|unwind)\b", re.I),
        "error path OR ENOMEM OR goto OR cleanup",
    ),
    (
        "performance",
        re.compile(r"\b(perf|performance|fast\s*path|optimiz|benchmark|cycles)\b", re.I),
        "performance OR optimization OR benchmark OR fast path",
    ),
    (
        "security",
        re.compile(r"\b(overflow|bounds|copy_from_user|untrusted|CVE|security)\b", re.I),
        "security OR overflow OR copy_from_user OR bounds",
    ),
]


def suggest_queries(diff_text: str) -> list[tuple[str, str]]:
    hits: list[tuple[str, str]] = []
    for name, pat, q in THEME_QUERIES:
        if pat.search(diff_text):
            hits.append((name, q))
    if not hits:
        hits = [
            ("general", "simple OR obvious OR wrong OR broken"),
            ("process", "changelog OR patch OR reject OR NAK"),
        ]
    return hits


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=str(DEFAULT_DB))
    p.add_argument("--diff", type=Path, help="Diff file (default: stdin if piped)")
    p.add_argument("-n", "--limit", type=int, default=5)
    args = p.parse_args(argv)

    if args.diff:
        text = args.diff.read_text(encoding="utf-8", errors="replace")
    elif not sys.stdin.isatty():
        text = sys.stdin.read()
    else:
        text = ""

    print(f"doctrine: {DOCTRINE}")
    print(f"doctrine_exists: {DOCTRINE.is_file()}")
    conn = connect(Path(args.db))
    init_db(conn)
    n = count_messages(conn)
    print(f"corpus_messages: {n}")
    print()

    queries = suggest_queries(text)
    print("## Suggested corpus queries")
    for name, q in queries:
        print(f"- ({name}) {q}")
    print()

    if n == 0:
        print("## Hits")
        print("corpus empty — doctrine-only review")
        return 0

    print("## Top hits")
    seen: set[str] = set()
    for name, q in queries:
        print(f"### {name}: {q}")
        for row in search(conn, q, limit=args.limit):
            mid = str(row.get("message_id") or "")
            if mid in seen:
                continue
            seen.add(mid)
            print(f"- {row.get('subject')}")
            print(f"  date: {row.get('date')}")
            print(f"  id:   {mid}")
            print(f"  url:  {row.get('lore_url')}")
            snip = str(row.get("snip") or "").replace("\n", " ")
            if snip:
                print(f"  snip: {snip[:200]}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
