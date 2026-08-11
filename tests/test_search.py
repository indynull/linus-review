from __future__ import annotations

import json
from pathlib import Path

import search as search_mod
from helpers import make_message, seed
from store import upsert_messages


def test_query_empty_corpus(db_path: Path, capsys: object) -> None:
    rc = search_mod.main(["--db", str(db_path), "query", "userspace"])
    assert rc == 1
    err = capsys.readouterr().err  # type: ignore[attr-defined]
    assert "corpus empty" in err


def test_query_json_truncated_and_full(conn: object, db_path: Path, capsys: object) -> None:
    seed(conn, [make_message(body="x" * 50)])  # type: ignore[arg-type]
    rc = search_mod.main(
        ["--db", str(db_path), "query", "userspace", "--json", "--body-chars", "4"]
    )
    assert rc == 0
    rows = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert rows[0]["body"] == "xxxx"

    rc = search_mod.main(
        ["--db", str(db_path), "query", "userspace", "--json", "--full", "--body-chars", "8"]
    )
    assert rc == 0
    rows = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert rows[0]["body"].startswith("x")


def test_query_no_hits(conn: object, db_path: Path, capsys: object) -> None:
    seed(conn)  # type: ignore[arg-type]
    rc = search_mod.main(["--db", str(db_path), "query", "zzzz-no-such-term"])
    assert rc == 0
    assert "no hits" in capsys.readouterr().out  # type: ignore[attr-defined]


def test_query_text_with_and_without_url_snip(conn: object, db_path: Path, capsys: object) -> None:
    upsert_messages(
        conn,  # type: ignore[arg-type]
        [
            make_message(
                "<full@example.com>",
                subject="locking race",
                body="a race in the mutex path",
            ),
            make_message(
                "<bare@example.com>",
                subject="quiet",
                body="mutex only",
                lore_url="",
            ),
        ],
    )
    rc = search_mod.main(["--db", str(db_path), "query", "mutex", "--full", "--body-chars", "20"])
    assert rc == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "locking race" in out
    assert "url:" in out
    assert "body:" in out


def test_show_missing_json_and_text(conn: object, db_path: Path, capsys: object) -> None:
    seed(conn)  # type: ignore[arg-type]
    assert search_mod.main(["--db", str(db_path), "show", "missing@x"]) == 1
    assert "not found" in capsys.readouterr().err  # type: ignore[attr-defined]

    assert search_mod.main(["--db", str(db_path), "show", "a@example.com", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert data["message_id"] == "<a@example.com>"

    assert search_mod.main(["--db", str(db_path), "show", "<a@example.com>"]) == 0
    assert "Subject:" in capsys.readouterr().out  # type: ignore[attr-defined]


def test_stats_empty_and_populated(conn: object, db_path: Path, capsys: object) -> None:
    assert search_mod.main(["--db", str(db_path), "stats"]) == 0
    assert "messages: 0" in capsys.readouterr().out  # type: ignore[attr-defined]
    seed(conn)  # type: ignore[arg-type]
    assert search_mod.main(["--db", str(db_path), "stats"]) == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "messages: 1" in out
    assert "frequent subjects" in out
