from __future__ import annotations

import json
from pathlib import Path

from helpers import make_message, seed
from store import (
    DEFAULT_DB,
    connect,
    count_messages,
    export_jsonl,
    get_message,
    get_meta,
    init_db,
    message_to_dict,
    search,
    set_meta,
    upsert_messages,
)


def test_connect_default_path(tmp_path: Path, monkeypatch: object) -> None:
    target = tmp_path / "nested" / "corpus.sqlite3"
    monkeypatch.setattr("store.DEFAULT_DB", target)  # type: ignore[attr-defined]
    conn = connect()
    init_db(conn)
    assert target.is_file()
    assert DEFAULT_DB.name == "corpus.sqlite3"


def test_upsert_empty_and_conflict(conn: object) -> None:
    assert upsert_messages(conn, []) == 0  # type: ignore[arg-type]
    first = make_message(body="one")
    assert upsert_messages(conn, [first]) == 1  # type: ignore[arg-type]
    updated = make_message(body="two", subject="changed")
    assert upsert_messages(conn, [updated]) == 1  # type: ignore[arg-type]
    row = get_message(conn, "<a@example.com>")  # type: ignore[arg-type]
    assert row is not None
    assert row["body"] == "two"
    assert row["subject"] == "changed"
    assert count_messages(conn) == 1  # type: ignore[arg-type]


def test_meta_roundtrip(conn: object) -> None:
    assert get_meta(conn, "missing") is None  # type: ignore[arg-type]
    set_meta(conn, "k", "v")  # type: ignore[arg-type]
    assert get_meta(conn, "k") == "v"  # type: ignore[arg-type]
    set_meta(conn, "k", "w")  # type: ignore[arg-type]
    assert get_meta(conn, "k") == "w"  # type: ignore[arg-type]


def test_search_empty_query_and_fts(conn: object) -> None:
    seed(conn)  # type: ignore[arg-type]
    assert search(conn, "   ") == []  # type: ignore[arg-type]
    hits = search(conn, "userspace", limit=5)  # type: ignore[arg-type]
    assert len(hits) == 1
    assert "userspace" in str(hits[0]["body"])


def test_search_like_fallback(conn: object) -> None:
    seed(conn)  # type: ignore[arg-type]
    hits = search(conn, "AND")  # type: ignore[arg-type]
    assert isinstance(hits, list)


def test_get_message_id_shapes(conn: object) -> None:
    seed(conn)  # type: ignore[arg-type]
    assert get_message(conn, "<a@example.com>") is not None  # type: ignore[arg-type]
    assert get_message(conn, "a@example.com") is not None  # type: ignore[arg-type]
    assert get_message(conn, "nope@example.com") is None  # type: ignore[arg-type]


def test_export_and_dict(conn: object, tmp_path: Path) -> None:
    msg = make_message()
    seed(conn, [msg])  # type: ignore[arg-type]
    out = tmp_path / "out" / "messages.jsonl"
    assert export_jsonl(conn, out) == 1  # type: ignore[arg-type]
    line = json.loads(out.read_text(encoding="utf-8"))
    assert line["message_id"] == msg.message_id
    dumped = message_to_dict(msg)
    assert dumped["subject"] == msg.subject
    assert dumped["message_id"] == msg.message_id
    assert msg.to_row()[0] == msg.message_id
