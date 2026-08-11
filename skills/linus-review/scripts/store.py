"""SQLite + FTS5 store for Linus Torvalds review corpus."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "corpus.sqlite3"

# Author match: historical and current addresses.
LINUS_FROM_RE = (
    r"(?im)^From:\s*.*Linus\s+Torvalds"
    r"|^From:\s*.*<torvalds@(?:linux-foundation\.org|osdl\.org|transmeta\.com|"
    r"linux\.foundation\.org|kernel\.org)>"
)


@dataclass
class Message:
    message_id: str
    list_id: str
    date: str
    subject: str
    from_header: str
    in_reply_to: str
    body: str
    raw_path: str = ""
    lore_url: str = ""
    epoch: str = ""
    commit_sha: str = ""

    def to_row(self) -> tuple[object, ...]:
        return (
            self.message_id,
            self.list_id,
            self.date,
            self.subject,
            self.from_header,
            self.in_reply_to,
            self.body,
            self.raw_path,
            self.lore_url,
            self.epoch,
            self.commit_sha,
        )


SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    message_id   TEXT PRIMARY KEY,
    list_id      TEXT NOT NULL DEFAULT 'lkml',
    date         TEXT NOT NULL DEFAULT '',
    subject      TEXT NOT NULL DEFAULT '',
    from_header  TEXT NOT NULL DEFAULT '',
    in_reply_to  TEXT NOT NULL DEFAULT '',
    body         TEXT NOT NULL DEFAULT '',
    raw_path     TEXT NOT NULL DEFAULT '',
    lore_url     TEXT NOT NULL DEFAULT '',
    epoch        TEXT NOT NULL DEFAULT '',
    commit_sha   TEXT NOT NULL DEFAULT '',
    ingested_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    message_id UNINDEXED,
    subject,
    body,
    from_header,
    content='messages',
    content_rowid='rowid',
    tokenize='porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
  INSERT INTO messages_fts(rowid, message_id, subject, body, from_header)
  VALUES (new.rowid, new.message_id, new.subject, new.body, new.from_header);
END;

CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
  INSERT INTO messages_fts(messages_fts, rowid, message_id, subject, body, from_header)
  VALUES ('delete', old.rowid, old.message_id, old.subject, old.body, old.from_header);
END;

CREATE TRIGGER IF NOT EXISTS messages_au AFTER UPDATE ON messages BEGIN
  INSERT INTO messages_fts(messages_fts, rowid, message_id, subject, body, from_header)
  VALUES ('delete', old.rowid, old.message_id, old.subject, old.body, old.from_header);
  INSERT INTO messages_fts(rowid, message_id, subject, body, from_header)
  VALUES (new.rowid, new.message_id, new.subject, new.body, new.from_header);
END;

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_date ON messages(date);
CREATE INDEX IF NOT EXISTS idx_messages_list ON messages(list_id);
"""


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or DEFAULT_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def upsert_messages(conn: sqlite3.Connection, messages: list[Message]) -> int:
    if not messages:
        return 0
    sql = """
    INSERT INTO messages (
        message_id, list_id, date, subject, from_header, in_reply_to,
        body, raw_path, lore_url, epoch, commit_sha
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(message_id) DO UPDATE SET
        list_id=excluded.list_id,
        date=excluded.date,
        subject=excluded.subject,
        from_header=excluded.from_header,
        in_reply_to=excluded.in_reply_to,
        body=excluded.body,
        raw_path=excluded.raw_path,
        lore_url=excluded.lore_url,
        epoch=excluded.epoch,
        commit_sha=excluded.commit_sha,
        ingested_at=datetime('now')
    """
    conn.executemany(sql, [m.to_row() for m in messages])
    conn.commit()
    return len(messages)


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return None if row is None else str(row["value"])


def count_messages(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) AS n FROM messages").fetchone()
    return int(row["n"])


def search(
    conn: sqlite3.Connection,
    query: str,
    *,
    limit: int = 10,
) -> list[dict[str, object]]:
    """Full-text search; falls back to LIKE if FTS query is empty/invalid."""
    q = query.strip()
    if not q:
        return []
    try:
        rows = conn.execute(
            """
            SELECT m.message_id, m.list_id, m.date, m.subject, m.from_header,
                   m.in_reply_to, m.body, m.lore_url, m.epoch,
                   snippet(messages_fts, 2, '>>>', '<<<', '…', 32) AS snip,
                   bm25(messages_fts) AS rank
            FROM messages_fts
            JOIN messages m ON m.rowid = messages_fts.rowid
            WHERE messages_fts MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (q, limit),
        ).fetchall()
    except sqlite3.OperationalError:
        like = f"%{q}%"
        rows = conn.execute(
            """
            SELECT message_id, list_id, date, subject, from_header,
                   in_reply_to, body, lore_url, epoch,
                   substr(body, 1, 240) AS snip,
                   0.0 AS rank
            FROM messages
            WHERE subject LIKE ? OR body LIKE ?
            ORDER BY date DESC
            LIMIT ?
            """,
            (like, like, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def get_message(conn: sqlite3.Connection, message_id: str) -> dict[str, object] | None:
    mid = message_id.strip()
    if mid.startswith("<") and mid.endswith(">"):
        mid_bare = mid[1:-1]
    else:
        mid_bare = mid
        mid = f"<{mid}>"
    row = conn.execute(
        "SELECT * FROM messages WHERE message_id IN (?, ?, ?)",
        (mid, mid_bare, f"<{mid_bare}>"),
    ).fetchone()
    return None if row is None else dict(row)


def export_jsonl(conn: sqlite3.Connection, path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", encoding="utf-8") as fh:
        for row in conn.execute("SELECT * FROM messages ORDER BY date"):
            fh.write(json.dumps(dict(row), ensure_ascii=False) + "\n")
            n += 1
    return n


def message_to_dict(m: Message) -> dict[str, object]:
    return asdict(m)
