#!/usr/bin/env python3
"""Ingest Linus Torvalds messages from lore.kernel.org public-inbox git clones.

Does NOT scrape the lore web UI (Anubis blocks bots). Uses the supported
git-clone archives: https://lore.kernel.org/<list>/<epoch>
"""

from __future__ import annotations

import argparse
import email
import email.policy
import re
import subprocess
import sys
from collections.abc import Iterator
from email.message import EmailMessage
from pathlib import Path

from store import (
    DEFAULT_DB,
    LINUS_FROM_RE,
    Message,
    connect,
    count_messages,
    init_db,
    set_meta,
    upsert_messages,
)

SKILL_ROOT = Path(__file__).resolve().parent.parent
LORE_DIR = SKILL_ROOT / "data" / "lore"

DEFAULT_LIST = "lkml"
LORE_CLONE_BASE = "https://lore.kernel.org"

LINUS_RE = re.compile(LINUS_FROM_RE)
MID_RE = re.compile(r"(?im)^Message-ID:\s*(.+)$")
SUBJECT_RE = re.compile(r"(?im)^Subject:\s*(.+)$")
DATE_RE = re.compile(r"(?im)^Date:\s*(.+)$")
FROM_RE = re.compile(r"(?im)^From:\s*(.+)$")
IRT_RE = re.compile(r"(?im)^In-Reply-To:\s*(.+)$")


def run(cmd: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=cwd,
        check=True,
        text=True,
        capture_output=True,
    )


def list_remote_epochs(list_id: str, max_epoch: int = 40) -> list[int]:
    found: list[int] = []
    for i in range(max_epoch + 1):
        url = f"{LORE_CLONE_BASE}/{list_id}/{i}"
        try:
            subprocess.run(
                ["git", "ls-remote", url, "HEAD"],
                check=True,
                capture_output=True,
                text=True,
                timeout=60,
            )
            found.append(i)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if found and i > found[-1] + 2:
                break
    return found


def clone_or_fetch(list_id: str, epoch: int, lore_dir: Path) -> Path:
    dest = lore_dir / f"{list_id}-{epoch}.git"
    url = f"{LORE_CLONE_BASE}/{list_id}/{epoch}"
    lore_dir.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        print(f"fetch {dest.name} …", flush=True)
        run(["git", "fetch", "--all", "--prune"], cwd=dest)
        return dest
    print(f"clone {url} → {dest} …", flush=True)
    run(["git", "clone", "--bare", url, str(dest)])
    return dest


def iter_commit_shas(repo: Path) -> list[str]:
    out = run(["git", "rev-list", "--reverse", "HEAD"], cwd=repo)
    return [line.strip() for line in out.stdout.splitlines() if line.strip()]


def is_linus_raw(raw: str) -> bool:
    header, _, _ = raw.partition("\n\n")
    if not header:
        header = raw[:4000]
    return bool(LINUS_RE.search(header))


def iter_message_blobs(repo: Path, *, batch_size: int = 2000) -> Iterator[tuple[str, str]]:
    """Yield (commit_sha, raw_rfc822) for every message in a public-inbox clone.

    public-inbox v1 epochs: each commit has a single blob path ``m``.
    Streams via ``git cat-file --batch`` in moderate batches so the pipe
    cannot deadlock (full-epoch stdin write + unread stdout fills buffers).
    """
    shas = iter_commit_shas(repo)
    if not shas:
        return

    for start in range(0, len(shas), batch_size):
        chunk = shas[start : start + batch_size]
        proc = subprocess.Popen(
            ["git", "cat-file", "--batch"],
            cwd=repo,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        assert proc.stdin is not None and proc.stdout is not None
        spec = "\n".join(f"{sha}:m" for sha in chunk) + "\n"
        proc.stdin.write(spec.encode("utf-8", errors="surrogateescape"))
        proc.stdin.close()
        stdout = proc.stdout
        try:
            for _sha in chunk:
                header = stdout.readline()
                if not header:
                    break
                line = header.decode("utf-8", errors="replace").rstrip("\n")
                if line.endswith(" missing"):
                    continue
                parts = line.rsplit(" ", 2)
                if len(parts) < 3 or parts[1] != "blob":
                    continue
                size = int(parts[2])
                data = stdout.read(size)
                stdout.read(1)
                yield _sha, data.decode("utf-8", errors="replace")
        finally:
            try:
                stdout.close()
            except OSError:
                pass
            proc.wait(timeout=120)


def header_value(msg: EmailMessage, name: str) -> str:
    val = msg.get(name)
    if val is None:
        return ""
    if isinstance(val, str):
        return " ".join(val.split())
    return " ".join(str(val).split())


def _plain_part_text(part: EmailMessage) -> str:
    try:
        content = part.get_content()
        return content if isinstance(content, str) else str(content)
    except (KeyError, LookupError, ValueError):
        payload = part.get_payload(decode=True)
        if isinstance(payload, bytes):
            return payload.decode("utf-8", errors="replace")
        return ""


def body_text(msg: EmailMessage) -> str:
    if msg.is_multipart():
        parts: list[str] = []
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                parts.append(_plain_part_text(part))
        return "\n".join(parts).strip()
    text = _plain_part_text(msg)
    if text:
        return text.strip()
    payload = msg.get_payload(decode=False)
    return str(payload or "").strip()


def parse_raw(
    raw: str,
    *,
    list_id: str,
    epoch: str,
    commit_sha: str,
) -> Message | None:
    try:
        msg = email.message_from_string(raw, policy=email.policy.default)
    except (ValueError, AttributeError):
        return _parse_raw_fallback(raw, list_id=list_id, epoch=epoch, commit_sha=commit_sha)

    mid = header_value(msg, "Message-ID")
    if not mid:
        return None
    subject = header_value(msg, "Subject")
    from_h = header_value(msg, "From")
    date = header_value(msg, "Date")
    irt = header_value(msg, "In-Reply-To")
    body = body_text(msg)
    mid_bare = mid.strip("<>")
    lore_url = f"https://lore.kernel.org/{list_id}/{mid_bare}/"
    return Message(
        message_id=mid if mid.startswith("<") else f"<{mid}>",
        list_id=list_id,
        date=date,
        subject=subject,
        from_header=from_h,
        in_reply_to=irt,
        body=body,
        raw_path=f"{commit_sha}:m",
        lore_url=lore_url,
        epoch=epoch,
        commit_sha=commit_sha,
    )


def _parse_raw_fallback(
    raw: str,
    *,
    list_id: str,
    epoch: str,
    commit_sha: str,
) -> Message | None:
    mid_m = MID_RE.search(raw)
    if not mid_m:
        return None
    mid = mid_m.group(1).strip()
    subject = SUBJECT_RE.search(raw)
    from_h = FROM_RE.search(raw)
    date = DATE_RE.search(raw)
    irt = IRT_RE.search(raw)
    _, _, body = raw.partition("\n\n")
    mid_bare = mid.strip("<>")
    return Message(
        message_id=mid if mid.startswith("<") else f"<{mid}>",
        list_id=list_id,
        date=date.group(1).strip() if date else "",
        subject=subject.group(1).strip() if subject else "",
        from_header=from_h.group(1).strip() if from_h else "",
        in_reply_to=irt.group(1).strip() if irt else "",
        body=body.strip(),
        raw_path=f"{commit_sha}:m",
        lore_url=f"https://lore.kernel.org/{list_id}/{mid_bare}/",
        epoch=epoch,
        commit_sha=commit_sha,
    )


def scan_repo(
    repo: Path,
    *,
    list_id: str,
    epoch: str,
    progress_every: int = 20000,
) -> list[Message]:
    print(f"scan {repo.name}: streaming…", flush=True)
    found: list[Message] = []
    total = 0
    for i, (_sha, raw) in enumerate(iter_message_blobs(repo), 1):
        total = i
        if progress_every and i % progress_every == 0:
            print(f"  … {i} msgs, {len(found)} linus hits", flush=True)
        if not is_linus_raw(raw):
            continue
        parsed = parse_raw(raw, list_id=list_id, epoch=epoch, commit_sha=_sha)
        if parsed is not None:
            found.append(parsed)
    print(
        f"  done {repo.name}: scanned≈{total}, Linus messages={len(found)}",
        flush=True,
    )
    return found


def cmd_clone(args: argparse.Namespace) -> int:
    epochs = _parse_epochs(args.epochs, list_id=args.list)
    lore_dir = Path(args.lore_dir)
    for ep in epochs:
        clone_or_fetch(args.list, ep, lore_dir)
    print(f"epochs ready: {epochs}")
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    conn = connect(Path(args.db))
    init_db(conn)
    lore_dir = Path(args.lore_dir)
    repos = sorted(lore_dir.glob(f"{args.list}-*.git"))
    if args.repo:
        repos = [Path(args.repo)]
    if not repos:
        print(f"no clones under {lore_dir}; run: ingest.py clone", file=sys.stderr)
        return 1
    batch: list[Message] = []
    total = 0
    for repo in repos:
        epoch = repo.stem.split("-")[-1]
        msgs = scan_repo(repo, list_id=args.list, epoch=epoch)
        batch.extend(msgs)
        if len(batch) >= 200:
            total += upsert_messages(conn, batch)
            batch.clear()
    if batch:
        total += upsert_messages(conn, batch)
    set_meta(conn, "last_scan", f"list={args.list} upserted≈{total}")
    print(f"upserted {total}; corpus size {count_messages(conn)}")
    return 0


def cmd_refresh(args: argparse.Namespace) -> int:
    rc = cmd_clone(args)
    if rc != 0:
        return rc
    return cmd_scan(args)


def cmd_status(args: argparse.Namespace) -> int:
    db = Path(args.db)
    lore_dir = Path(args.lore_dir)
    print(f"db: {db} exists={db.exists()}")
    if db.exists():
        conn = connect(db)
        init_db(conn)
        print(f"messages: {count_messages(conn)}")
    print(f"lore_dir: {lore_dir}")
    if lore_dir.exists():
        for p in sorted(lore_dir.glob("*.git")):
            try:
                n = len(iter_commit_shas(p))
            except subprocess.CalledProcessError:
                n = -1
            print(f"  {p.name}: commits={n} size={_du(p)}")
    return 0


def cmd_discover(args: argparse.Namespace) -> int:
    epochs = list_remote_epochs(args.list)
    print(f"{args.list} epochs: {epochs}")
    if epochs:
        print(f"newest: {epochs[-1]}  clone tip: --epochs {max(0, epochs[-1] - 1)}-{epochs[-1]}")
    return 0


def _du(path: Path) -> str:
    try:
        out = run(["du", "-sh", str(path)])
        return out.stdout.split()[0]
    except (subprocess.CalledProcessError, IndexError):
        return "?"


def _parse_epochs(spec: str | None, *, list_id: str) -> list[int]:
    if not spec or spec == "latest":
        found = list_remote_epochs(list_id)
        if not found:
            raise SystemExit(f"no epochs found for {list_id}")
        return found[-2:] if len(found) >= 2 else found
    if "-" in spec:
        a, b = spec.split("-", 1)
        return list(range(int(a), int(b) + 1))
    return [int(x) for x in spec.split(",") if x.strip() != ""]


def _add_global_opts(p: argparse.ArgumentParser) -> None:
    p.add_argument("--db", default=str(DEFAULT_DB), help="SQLite corpus path")
    p.add_argument("--lore-dir", default=str(LORE_DIR), help="Directory for bare clones")
    p.add_argument("--list", default=DEFAULT_LIST, help="lore list id (default: lkml)")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    _add_global_opts(p)
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("discover", help="List remote public-inbox epochs")
    _add_global_opts(c)
    c.set_defaults(func=cmd_discover)

    c = sub.add_parser("clone", help="git clone/fetch lore epochs")
    _add_global_opts(c)
    c.add_argument(
        "--epochs",
        default="latest",
        help="latest | N | N-M | a,b,c  (default: latest two epochs)",
    )
    c.set_defaults(func=cmd_clone)

    c = sub.add_parser("scan", help="Scan local clones for Linus messages → SQLite")
    _add_global_opts(c)
    c.add_argument("--repo", default="", help="Single bare repo path (optional)")
    c.set_defaults(func=cmd_scan)

    c = sub.add_parser("refresh", help="clone/fetch + scan")
    _add_global_opts(c)
    c.add_argument("--epochs", default="latest")
    c.set_defaults(func=cmd_refresh)

    c = sub.add_parser("status", help="Show corpus and clone status")
    _add_global_opts(c)
    c.set_defaults(func=cmd_status)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
