#!/usr/bin/env python3
"""Search the local Linus review corpus (FTS5)."""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
from pathlib import Path

from store import DEFAULT_DB, connect, count_messages, get_message, init_db, search


def cmd_search(args: argparse.Namespace) -> int:
    conn = connect(Path(args.db))
    init_db(conn)
    n = count_messages(conn)
    if n == 0:
        print(
            "corpus empty — run: python ingest.py refresh --epochs latest",
            file=sys.stderr,
        )
        return 1
    rows = search(conn, args.query, limit=args.limit)
    if args.json:
        out = []
        for r in rows:
            item = dict(r)
            body = str(item.get("body") or "")
            if not args.full:
                item["body"] = body[: args.body_chars]
            out.append(item)
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0
    if not rows:
        print(f"no hits for: {args.query!r}  (corpus={n})")
        return 0
    print(f"# {len(rows)} hits (corpus={n})  query={args.query!r}\n")
    for i, r in enumerate(rows, 1):
        subj = r.get("subject") or ""
        date = r.get("date") or ""
        mid = r.get("message_id") or ""
        url = r.get("lore_url") or ""
        snip = r.get("snip") or ""
        print(f"## {i}. {subj}")
        print(f"date: {date}")
        print(f"id:   {mid}")
        if url:
            print(f"url:  {url}")
        if snip:
            print("snip:")
            print(textwrap.indent(str(snip).strip(), "  "))
        if args.full:
            body = str(r.get("body") or "").strip()
            print("body:")
            print(textwrap.indent(body[: args.body_chars], "  "))
        print()
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    conn = connect(Path(args.db))
    init_db(conn)
    row = get_message(conn, args.message_id)
    if row is None:
        print(f"not found: {args.message_id}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(dict(row), indent=2, ensure_ascii=False))
        return 0
    print(f"Subject: {row.get('subject')}")
    print(f"From:    {row.get('from_header')}")
    print(f"Date:    {row.get('date')}")
    print(f"ID:      {row.get('message_id')}")
    print(f"URL:     {row.get('lore_url')}")
    print(f"In-Reply-To: {row.get('in_reply_to')}")
    print()
    print(row.get("body") or "")
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    conn = connect(Path(args.db))
    init_db(conn)
    n = count_messages(conn)
    print(f"messages: {n}")
    print(f"db: {args.db}")
    if n:
        row = conn.execute("SELECT MIN(date) AS first, MAX(date) AS last FROM messages").fetchone()
        print(f"date range (header strings): {row['first']} … {row['last']}")
        top = conn.execute(
            """
            SELECT substr(subject, 1, 72) AS s, COUNT(*) AS c
            FROM messages GROUP BY subject ORDER BY c DESC LIMIT 5
            """
        ).fetchall()
        print("frequent subjects (top 5):")
        for t in top:
            print(f"  {t['c']:4d}  {t['s']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=str(DEFAULT_DB))
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("query", help="FTS search")
    s.add_argument("query", help="FTS5 query (e.g. userspace OR regression)")
    s.add_argument("-n", "--limit", type=int, default=8)
    s.add_argument("--json", action="store_true")
    s.add_argument("--full", action="store_true", help="Include body text")
    s.add_argument("--body-chars", type=int, default=2000)
    s.set_defaults(func=cmd_search)

    s = sub.add_parser("show", help="Show one message by Message-ID")
    s.add_argument("message_id")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("stats", help="Corpus stats")
    s.set_defaults(func=cmd_stats)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
