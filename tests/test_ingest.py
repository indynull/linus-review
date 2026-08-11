from __future__ import annotations

import argparse
import io
import subprocess
from email.message import EmailMessage
from pathlib import Path

import ingest
from helpers import make_message
from store import connect, count_messages, get_meta

LINUS_MAIL = """From: Linus Torvalds <torvalds@linux-foundation.org>
Message-ID: <linus@example.com>
Subject: Re: userspace
Date: Tue, 1 Jan 2020 00:00:00 +0000
In-Reply-To: <prev@example.com>

This breaks userspace.
"""

OTHER_MAIL = """From: Someone Else <dev@example.com>
Message-ID: <other@example.com>
Subject: hi

not linus
"""


class FakeStdout:
    def __init__(self, chunks: list[bytes], *, fail_close: bool = False) -> None:
        self._buf = io.BytesIO(b"".join(chunks))
        self._fail_close = fail_close

    def readline(self) -> bytes:
        return self._buf.readline()

    def read(self, n: int) -> bytes:
        return self._buf.read(n)

    def close(self) -> None:
        if self._fail_close:
            raise OSError("close failed")


class FakePopen:
    def __init__(self, stdout: FakeStdout) -> None:
        self.stdin = io.BytesIO()
        self.stdout = stdout

    def wait(self, timeout: int | None = None) -> int:
        return 0


def _ns(**kwargs: object) -> argparse.Namespace:
    return argparse.Namespace(**kwargs)


def test_run_and_du(tmp_path: Path, monkeypatch: object) -> None:
    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 0, stdout="12M\t.\n", stderr="")

    monkeypatch.setattr(ingest.subprocess, "run", fake_run)  # type: ignore[attr-defined]
    out = ingest.run(["du", "-sh", str(tmp_path)])
    assert "12M" in out.stdout
    assert ingest._du(tmp_path) == "12M"

    def boom(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(ingest, "run", boom)  # type: ignore[attr-defined]
    assert ingest._du(tmp_path) == "?"


def test_list_remote_epochs(monkeypatch: object) -> None:
    calls: list[int] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        url = cmd[2]
        epoch = int(url.rstrip("/").rsplit("/", 1)[-1])
        calls.append(epoch)
        if epoch in {0, 1, 5}:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if epoch == 2:
            raise subprocess.TimeoutExpired(cmd, 60)
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(ingest.subprocess, "run", fake_run)  # type: ignore[attr-defined]
    found = ingest.list_remote_epochs("lkml", max_epoch=10)
    assert found == [0, 1]
    assert 5 not in found


def test_list_remote_epochs_keeps_scanning_small_gap(monkeypatch: object) -> None:
    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        epoch = int(cmd[2].rstrip("/").rsplit("/", 1)[-1])
        if epoch in {0, 2}:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(ingest.subprocess, "run", fake_run)  # type: ignore[attr-defined]
    assert ingest.list_remote_epochs("lkml", max_epoch=5) == [0, 2]


def test_clone_or_fetch(tmp_path: Path, monkeypatch: object) -> None:
    seen: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(ingest, "run", fake_run)  # type: ignore[attr-defined]
    dest = ingest.clone_or_fetch("lkml", 19, tmp_path)
    assert dest.name == "lkml-19.git"
    assert any("clone" in c for c in seen)
    dest.mkdir()
    dest2 = ingest.clone_or_fetch("lkml", 19, tmp_path)
    assert dest2 == dest
    assert any(c[:2] == ["git", "fetch"] for c in seen)


def test_iter_commit_shas(tmp_path: Path, monkeypatch: object) -> None:
    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 0, "aaa\n\nbbb\n", "")

    monkeypatch.setattr(ingest, "run", fake_run)  # type: ignore[attr-defined]
    assert ingest.iter_commit_shas(tmp_path) == ["aaa", "bbb"]


def test_is_linus_raw() -> None:
    assert ingest.is_linus_raw(LINUS_MAIL)
    assert not ingest.is_linus_raw(OTHER_MAIL)
    assert not ingest.is_linus_raw("")


def test_iter_message_blobs_empty(monkeypatch: object, tmp_path: Path) -> None:
    monkeypatch.setattr(ingest, "iter_commit_shas", lambda _repo: [])  # type: ignore[attr-defined]
    assert list(ingest.iter_message_blobs(tmp_path)) == []


def _blob_header(sha: str, payload: bytes) -> list[bytes]:
    return [f"{sha} blob {len(payload)}\n".encode(), payload, b"\n"]


def test_iter_message_blobs_filters(monkeypatch: object, tmp_path: Path) -> None:
    payload = b"From: x\n\nbody"
    sha_ok, sha_miss, sha_tree, sha_short = "aa", "bb", "cc", "dd"
    chunks = (
        _blob_header(sha_ok, payload)
        + [b"bb missing\n"]
        + [b"cc commit 12\n"]
        + [b"only-two-fields\n"]
        + [b""]
    )
    fake = FakePopen(FakeStdout(chunks, fail_close=True))
    monkeypatch.setattr(
        ingest, "iter_commit_shas", lambda _r: [sha_ok, sha_miss, sha_tree, sha_short]
    )  # type: ignore[attr-defined]
    monkeypatch.setattr(ingest.subprocess, "Popen", lambda *a, **k: fake)  # type: ignore[attr-defined]
    rows = list(ingest.iter_message_blobs(tmp_path, batch_size=10))
    assert rows == [(sha_ok, payload.decode())]


def test_iter_message_blobs_eof(monkeypatch: object, tmp_path: Path) -> None:
    fake = FakePopen(FakeStdout([b""]))
    monkeypatch.setattr(ingest, "iter_commit_shas", lambda _r: ["aa"])  # type: ignore[attr-defined]
    monkeypatch.setattr(ingest.subprocess, "Popen", lambda *a, **k: fake)  # type: ignore[attr-defined]
    assert list(ingest.iter_message_blobs(tmp_path)) == []


def test_header_value_and_body_text() -> None:
    msg = EmailMessage()
    assert ingest.header_value(msg, "Subject") == ""
    msg["Subject"] = "Hello   world"
    assert ingest.header_value(msg, "Subject") == "Hello world"

    class OddHeader(EmailMessage):
        def get(self, name: str, failobj: object = None) -> object:
            if name == "X-Obj":
                return type("Odd", (), {"__str__": lambda self: "  odd  val  "})()
            return failobj

    assert ingest.header_value(OddHeader(), "X-Obj") == "odd val"

    plain = EmailMessage()
    plain.set_content("hello body")
    assert "hello body" in ingest.body_text(plain)

    multi = EmailMessage()
    multi.set_content("plain part")
    multi.add_alternative("<p>html</p>", subtype="html")
    assert "plain part" in ingest.body_text(multi)


def test_plain_part_text_fallbacks(monkeypatch: object) -> None:
    part = EmailMessage()
    part.set_content("ok")
    assert ingest._plain_part_text(part).strip() == "ok"

    class NonStr:
        def get_content(self) -> int:
            return 7

        def get_payload(self, decode: bool = False) -> None:
            return None

    assert ingest._plain_part_text(NonStr()) == "7"  # type: ignore[arg-type]

    class BoomBytes:
        def get_content(self) -> str:
            raise ValueError("bad")

        def get_payload(self, decode: bool = False) -> bytes:
            return b"decoded"

    assert ingest._plain_part_text(BoomBytes()) == "decoded"  # type: ignore[arg-type]

    class BoomEmpty:
        def get_content(self) -> str:
            raise KeyError("no")

        def get_payload(self, decode: bool = False) -> str:
            return "nope"

    assert ingest._plain_part_text(BoomEmpty()) == ""  # type: ignore[arg-type]


def test_body_text_blank_content_uses_payload() -> None:
    class Blank:
        def is_multipart(self) -> bool:
            return False

        def get_content(self) -> str:
            return ""

        def get_payload(self, decode: bool = False) -> str:
            return "fallback-payload"

    assert ingest.body_text(Blank()) == "fallback-payload"  # type: ignore[arg-type]


def test_body_text_empty_payload() -> None:
    class Empty:
        def is_multipart(self) -> bool:
            return False

        def get_content(self) -> str:
            raise ValueError("x")

        def get_payload(self, decode: bool = False) -> None:
            if decode:
                return None
            return None

        def get_content_type(self) -> str:
            return "text/plain"

    # _plain_part_text returns "" then body_text uses get_payload(decode=False)
    text = ingest.body_text(Empty())  # type: ignore[arg-type]
    assert text == ""


def test_parse_raw_success_and_no_mid() -> None:
    parsed = ingest.parse_raw(LINUS_MAIL, list_id="lkml", epoch="19", commit_sha="abc")
    assert parsed is not None
    assert parsed.message_id == "<linus@example.com>"
    assert parsed.subject == "Re: userspace"
    assert "userspace" in parsed.body
    assert parsed.lore_url.endswith("linus@example.com/")

    no_mid = "From: Linus Torvalds <torvalds@linux-foundation.org>\n\nbody\n"
    assert ingest.parse_raw(no_mid, list_id="lkml", epoch="1", commit_sha="x") is None

    bare = (
        "From: Linus Torvalds <torvalds@linux-foundation.org>\n"
        "Message-ID: bare-id@example.com\n\nhi\n"
    )
    parsed2 = ingest.parse_raw(bare, list_id="git", epoch="0", commit_sha="s")
    assert parsed2 is not None
    assert parsed2.message_id == "<bare-id@example.com>"


def test_parse_raw_fallback_on_parser_error(monkeypatch: object) -> None:
    def boom(raw: str, policy: object = None) -> EmailMessage:
        raise ValueError("parse fail")

    monkeypatch.setattr(ingest.email, "message_from_string", boom)  # type: ignore[attr-defined]
    parsed = ingest.parse_raw(LINUS_MAIL, list_id="lkml", epoch="1", commit_sha="z")
    assert parsed is not None
    assert parsed.subject == "Re: userspace"

    assert (
        ingest._parse_raw_fallback("no mid here", list_id="lkml", epoch="1", commit_sha="z") is None
    )
    sparse = "Message-ID: <only@id>\n\nbody-only"
    fb = ingest._parse_raw_fallback(sparse, list_id="lkml", epoch="1", commit_sha="z")
    assert fb is not None
    assert fb.subject == ""
    assert fb.from_header == ""
    assert fb.date == ""
    assert fb.in_reply_to == ""
    assert fb.body == "body-only"


def test_scan_repo_progress_and_skip(monkeypatch: object, tmp_path: Path, capsys: object) -> None:
    blobs = [
        ("1", OTHER_MAIL),
        ("2", LINUS_MAIL),
        ("3", "From: Linus Torvalds <torvalds@linux-foundation.org>\n\nno mid"),
    ]
    monkeypatch.setattr(ingest, "iter_message_blobs", lambda _r, **k: blobs)  # type: ignore[attr-defined]
    found = ingest.scan_repo(tmp_path / "lkml-1.git", list_id="lkml", epoch="1", progress_every=1)
    assert len(found) == 1
    assert found[0].message_id == "<linus@example.com>"
    assert "Linus messages=1" in capsys.readouterr().out  # type: ignore[attr-defined]


def test_parse_epochs(monkeypatch: object) -> None:
    monkeypatch.setattr(ingest, "list_remote_epochs", lambda _l: [10, 11, 12])  # type: ignore[attr-defined]
    assert ingest._parse_epochs("latest", list_id="lkml") == [11, 12]
    monkeypatch.setattr(ingest, "list_remote_epochs", lambda _l: [7])  # type: ignore[attr-defined]
    assert ingest._parse_epochs(None, list_id="lkml") == [7]
    monkeypatch.setattr(ingest, "list_remote_epochs", lambda _l: [])  # type: ignore[attr-defined]
    try:
        ingest._parse_epochs("latest", list_id="lkml")
        raise AssertionError("expected SystemExit")
    except SystemExit as exc:
        assert "no epochs" in str(exc)
    assert ingest._parse_epochs("3-5", list_id="lkml") == [3, 4, 5]
    assert ingest._parse_epochs("1,2,9", list_id="lkml") == [1, 2, 9]
    assert ingest._parse_epochs("4", list_id="lkml") == [4]


def test_cmd_clone(tmp_path: Path, monkeypatch: object, capsys: object) -> None:
    seen: list[int] = []
    monkeypatch.setattr(ingest, "_parse_epochs", lambda spec, list_id: [1, 2])  # type: ignore[attr-defined]

    def fake_clone(_list: str, epoch: int, _dir: Path) -> Path:
        seen.append(epoch)
        return tmp_path

    monkeypatch.setattr(ingest, "clone_or_fetch", fake_clone)
    rc = ingest.cmd_clone(_ns(epochs="latest", list="lkml", lore_dir=str(tmp_path)))
    assert rc == 0
    assert seen == [1, 2]
    assert "epochs ready" in capsys.readouterr().out  # type: ignore[attr-defined]


def test_cmd_scan_no_repos(tmp_path: Path, db_path: Path, capsys: object) -> None:
    rc = ingest.cmd_scan(_ns(db=str(db_path), lore_dir=str(tmp_path), list="lkml", repo=""))
    assert rc == 1
    assert "no clones" in capsys.readouterr().err  # type: ignore[attr-defined]


def test_cmd_scan_with_repos_and_batch(tmp_path: Path, db_path: Path, monkeypatch: object) -> None:
    repo = tmp_path / "lkml-3.git"
    repo.mkdir()
    msgs = [make_message(f"<m{i}@e.com>", subject=f"s{i}", body=f"b{i}") for i in range(201)]
    monkeypatch.setattr(ingest, "scan_repo", lambda *a, **k: msgs)  # type: ignore[attr-defined]
    rc = ingest.cmd_scan(_ns(db=str(db_path), lore_dir=str(tmp_path), list="lkml", repo=""))
    assert rc == 0
    conn = connect(db_path)
    assert count_messages(conn) == 201
    assert get_meta(conn, "last_scan") is not None


def test_cmd_scan_empty_scan_result(tmp_path: Path, db_path: Path, monkeypatch: object) -> None:
    repo = tmp_path / "lkml-0.git"
    repo.mkdir()
    monkeypatch.setattr(ingest, "scan_repo", lambda *a, **k: [])  # type: ignore[attr-defined]
    assert ingest.cmd_scan(_ns(db=str(db_path), lore_dir=str(tmp_path), list="lkml", repo="")) == 0


def test_cmd_scan_single_repo(tmp_path: Path, db_path: Path, monkeypatch: object) -> None:
    repo = tmp_path / "custom.git"
    repo.mkdir()
    monkeypatch.setattr(  # type: ignore[attr-defined]
        ingest,
        "scan_repo",
        lambda *a, **k: [make_message("<one@e.com>")],
    )
    rc = ingest.cmd_scan(
        _ns(db=str(db_path), lore_dir=str(tmp_path / "missing"), list="lkml", repo=str(repo))
    )
    assert rc == 0


def test_cmd_refresh(monkeypatch: object) -> None:
    monkeypatch.setattr(ingest, "cmd_clone", lambda _a: 1)  # type: ignore[attr-defined]
    assert ingest.cmd_refresh(_ns()) == 1
    monkeypatch.setattr(ingest, "cmd_clone", lambda _a: 0)  # type: ignore[attr-defined]
    monkeypatch.setattr(ingest, "cmd_scan", lambda _a: 0)  # type: ignore[attr-defined]
    assert ingest.cmd_refresh(_ns()) == 0


def test_cmd_status(
    tmp_path: Path, db_path: Path, conn: object, monkeypatch: object, capsys: object
) -> None:
    lore = tmp_path / "lore"
    lore.mkdir()
    good = lore / "lkml-1.git"
    good.mkdir()
    bad = lore / "lkml-2.git"
    bad.mkdir()

    def fake_shas(path: Path) -> list[str]:
        if path.name == "lkml-2.git":
            raise subprocess.CalledProcessError(1, ["git"])
        return ["a", "b"]

    monkeypatch.setattr(ingest, "iter_commit_shas", fake_shas)  # type: ignore[attr-defined]
    monkeypatch.setattr(ingest, "_du", lambda _p: "1K")  # type: ignore[attr-defined]
    missing_db = tmp_path / "no.db"
    assert ingest.cmd_status(_ns(db=str(missing_db), lore_dir=str(lore))) == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "exists=False" in out
    assert ingest.cmd_status(_ns(db=str(db_path), lore_dir=str(lore))) == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "messages:" in out
    assert "commits=-1" in out


def test_cmd_discover(monkeypatch: object, capsys: object) -> None:
    monkeypatch.setattr(ingest, "list_remote_epochs", lambda _l: [])  # type: ignore[attr-defined]
    assert ingest.cmd_discover(_ns(list="lkml")) == 0
    assert "epochs: []" in capsys.readouterr().out  # type: ignore[attr-defined]
    monkeypatch.setattr(ingest, "list_remote_epochs", lambda _l: [8, 9])  # type: ignore[attr-defined]
    assert ingest.cmd_discover(_ns(list="lkml")) == 0
    assert "newest: 9" in capsys.readouterr().out  # type: ignore[attr-defined]


def test_main_status(db_path: Path, tmp_path: Path) -> None:
    rc = ingest.main(["--db", str(db_path), "--lore-dir", str(tmp_path), "status"])
    assert rc == 0


def test_attribute_error_fallback(monkeypatch: object) -> None:
    def boom(raw: str, policy: object = None) -> EmailMessage:
        raise AttributeError("policy")

    monkeypatch.setattr(ingest.email, "message_from_string", boom)  # type: ignore[attr-defined]
    parsed = ingest.parse_raw(LINUS_MAIL, list_id="lkml", epoch="1", commit_sha="z")
    assert parsed is not None
