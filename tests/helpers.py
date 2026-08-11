from __future__ import annotations

import sqlite3

from store import Message, upsert_messages


def make_message(
    message_id: str = "<a@example.com>",
    *,
    subject: str = "Re: userspace regression",
    body: str = "This breaks userspace and is a regression.",
    date: str = "2020-01-01",
    from_header: str = "Linus Torvalds <torvalds@linux-foundation.org>",
    lore_url: str = "https://lore.kernel.org/lkml/a@example.com/",
    **kwargs: object,
) -> Message:
    fields: dict[str, object] = {
        "message_id": message_id,
        "list_id": "lkml",
        "date": date,
        "subject": subject,
        "from_header": from_header,
        "in_reply_to": "",
        "body": body,
        "lore_url": lore_url,
    }
    fields.update(kwargs)
    return Message(**fields)  # type: ignore[arg-type]


def seed(conn: sqlite3.Connection, messages: list[Message] | None = None) -> None:
    upsert_messages(conn, messages if messages is not None else [make_message()])
