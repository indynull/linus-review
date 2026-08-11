from __future__ import annotations

from pathlib import Path

import review_prep
from helpers import make_message, seed
from store import upsert_messages


def test_suggest_queries_each_theme_and_fallback() -> None:
    assert review_prep.suggest_queries("no matching tokens here") == [
        ("general", "simple OR obvious OR wrong OR broken"),
        ("process", "changelog OR patch OR reject OR NAK"),
    ]
    text = (
        "userspace ABI ioctl cleanup refactor fix bug spin_lock mutex "
        "kfree leak goto ENOMEM performance benchmark overflow CVE"
    )
    names = [n for n, _ in review_prep.suggest_queries(text)]
    assert names == [
        "userspace/ABI",
        "cleanup mix",
        "changelog",
        "locking",
        "memory/lifetime",
        "errors",
        "performance",
        "security",
    ]


def test_main_diff_file_empty_corpus(db_path: Path, tmp_path: Path, capsys: object) -> None:
    diff = tmp_path / "d.diff"
    diff.write_text("spin_lock race\n", encoding="utf-8")
    rc = review_prep.main(["--db", str(db_path), "--diff", str(diff)])
    assert rc == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "doctrine:" in out
    assert "corpus empty" in out
    assert "locking" in out


def test_main_tty_empty_stdin(db_path: Path, monkeypatch: object, capsys: object) -> None:
    monkeypatch.setattr(review_prep.sys.stdin, "isatty", lambda: True)  # type: ignore[attr-defined]
    rc = review_prep.main(["--db", str(db_path)])
    assert rc == 0
    assert "general" in capsys.readouterr().out  # type: ignore[attr-defined]


def test_main_piped_stdin_with_hits(
    conn: object, db_path: Path, monkeypatch: object, capsys: object
) -> None:
    seed(conn, [make_message(body="userspace regression ioctl fix")])  # type: ignore[arg-type]
    upsert_messages(conn, [make_message("<dup@x>", subject="dup", body="userspace")])  # type: ignore[arg-type]
    monkeypatch.setattr(review_prep.sys.stdin, "isatty", lambda: False)  # type: ignore[attr-defined]
    monkeypatch.setattr(review_prep.sys.stdin, "read", lambda: "userspace ioctl fix\n")  # type: ignore[attr-defined]
    rc = review_prep.main(["--db", str(db_path), "-n", "5"])
    assert rc == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "Top hits" in out
    assert "userspace" in out


def test_main_hit_without_snip(
    conn: object,
    db_path: Path,
    tmp_path: Path,
    monkeypatch: object,
    capsys: object,
) -> None:
    seed(conn, [make_message(subject="zzz", body="qqq")])  # type: ignore[arg-type]

    def fake_search(_conn: object, _q: str, *, limit: int = 5) -> list[dict[str, object]]:
        return [
            {
                "message_id": "<a@example.com>",
                "subject": "zzz",
                "date": "2020",
                "lore_url": "http://x",
                "snip": "",
            }
        ]

    monkeypatch.setattr(review_prep, "search", fake_search)  # type: ignore[attr-defined]
    diff = tmp_path / "n.diff"
    diff.write_text("plain text only\n", encoding="utf-8")
    assert review_prep.main(["--db", str(db_path), "--diff", str(diff)]) == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "zzz" in out
    assert "snip:" not in out
