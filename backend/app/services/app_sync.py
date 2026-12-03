"""What changed, for the iPhone and iPad app (``/api/app/1/changes`` and ``wait``, contract ``vertrag-app1.md`` 4).

The database numbers every change itself: a trigger on each table that holds a part of a day or a collection gives
that day or collection of that person the next number of the server (``db._APP_SYNC_TRIGGERS``, ``app_stamps``), on
whatever way the change came (the web, the app, ``/api/v1``, MCP, the planners, raw SQL). SQLite has one writer at a
time, so numbers are committed in the order they are given: a reader never sees 10 while 9 is still to come.

``changes`` reads the stamps of one account above a cursor, oldest first, and gives each entry as it stands now: a day
as its bundle (page, notes, photos, draft, who it is shared with, how many attachments), or ``gone`` when nothing is
left on it; a collection whole; a signal as nothing but its name. A restore lifts the counter over everything given out
before and sets the floor there: a cursor below the floor is ``410 cursor_expired``, and the app starts again from 0.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..errors import error
from ..models import Account, AppStamp, Attachment, Draft
from . import diary, photos, prompts, sharing, templates

#: Entries one page holds unless the app asks for fewer or more (1 to ``PAGE_MAX``), and about how many bytes a page
#: may hold: it ends after the entry that passes them (at least one entry).
PAGE = 100
PAGE_MAX = 500
PAGE_BYTES = 4 * 1024 * 1024

KINDS = ("day", "values", "templates", "prompts", "account", "signal")
SIGNALS = ("shared_with_me", "capsules", "family")


# --- The counter -----------------------------------------------------------------------------------------------------


def counter(db: Session) -> tuple[int, int]:
    """The last number given out and the floor below which a cursor is no longer taken."""
    row = db.execute(text("SELECT seq, floor FROM app_seq WHERE id = 1")).first()
    return (int(row[0]), int(row[1])) if row is not None else (0, 0)


def check_cursor(db: Session, cursor: int) -> None:
    """``410 cursor_expired`` for a cursor this server never gave out, or one from before a restore."""
    seq, floor = counter(db)
    if cursor > seq or (cursor and cursor < floor):
        raise error("cursor_expired", "Start again from the beginning: this server was restored.", 410)


def newest(db: Session, account_id: int) -> int:
    return int(db.scalar(select(func.max(AppStamp.seq)).where(AppStamp.user_id == account_id)) or 0)


def changed_since(db: Session, account_id: int, cursor: int) -> int | None:
    """The newest number of the account above ``cursor``, or None while nothing changed."""
    found = db.scalar(select(func.max(AppStamp.seq)).where(AppStamp.user_id == account_id, AppStamp.seq > cursor))
    return int(found) if found is not None else None


def lift_after_restore(before: int, connection: Any) -> None:
    """After a restore (``backup_hooks.apply``, on the restored file): the floor over everything given out before the
    restore and in the backup, the stamps of the backup above it. ``before`` is the counter of the database that was
    replaced. A backup from before the stamps gets the counter alone; the stamps follow at the next start
    (``db._additions_app_sync``)."""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS app_seq ( id INTEGER NOT NULL, seq INTEGER NOT NULL, "
        "floor INTEGER DEFAULT 0 NOT NULL, PRIMARY KEY (id) )"
    )
    row = connection.execute("SELECT seq FROM app_seq WHERE id = 1").fetchone()
    lifted = max(before, int(row[0]) if row else 0) + 1
    top = lifted
    # The stamps of the backup move above the floor (in their order): a full pass of the restored server gives out
    # cursors the server takes, and every cursor from before stays below.
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'app_stamps'").fetchone():
        connection.execute("UPDATE app_stamps SET seq = seq + ?", (lifted,))
        top = int(connection.execute("SELECT coalesce(max(seq), ?) FROM app_stamps", (lifted,)).fetchone()[0])
    connection.execute("INSERT INTO app_seq (id, seq, floor) VALUES (1, ?, ?) "
                       "ON CONFLICT (id) DO UPDATE SET seq = excluded.seq, floor = excluded.floor", (top, lifted))


def counter_of_file(connection: Any) -> int:
    """The counter of a database file (sqlite3), 0 when it has none."""
    try:
        row = connection.execute("SELECT seq FROM app_seq WHERE id = 1").fetchone()
    except Exception:  # noqa: BLE001 - a database from before the stamps
        return 0
    return int(row[0]) if row else 0


# --- What an entry holds ---------------------------------------------------------------------------------------------


def page_view(found: dict[str, Any] | None) -> dict[str, Any] | None:
    """The page of a day as the bundle has it: as ``GET /api/days/{date}`` without the date, and whether it is written
    (a title or a text; a page that does not open counts, so that it can be dealt with)."""
    if found is None:
        return None
    page = {key: value for key, value in found.items() if key != "date"}
    page["written"] = bool(found["unreadable"] or found["title"].strip() or found["text"].strip())
    return page


def draft_mark(db: Session, account_id: int, day: str) -> dict[str, Any] | None:
    """Only that a draft of the web stands, never what it holds (``GET days/{date}/draft`` reads it)."""
    row = db.execute(select(Draft.auto, Draft.base_revision, Draft.updated_at)
                     .where(Draft.user_id == account_id, Draft.date == day)).first()
    if row is None:
        return None
    return {"auto": bool(row.auto), "base_revision": row.base_revision, "updated_at": row.updated_at.isoformat()}


def bundle(db: Session, account_id: int, dek: bytes, day: str) -> dict[str, Any] | None:
    """Everything of one day the app keeps; None when nothing is left on it (no page, note, photo, draft or
    attachment): the day is gone."""
    page = page_view(diary.get_day(db, account_id, dek, day))
    notes = diary.list_notes(db, account_id, dek, day)
    pictures = photos.list_of_day(db, account_id, day)
    draft = draft_mark(db, account_id, day)
    attached = int(db.scalar(select(func.count()).select_from(Attachment)
                             .where(Attachment.user_id == account_id, Attachment.date == day)) or 0)
    if page is None and not notes and not pictures and draft is None and not attached:
        return None
    shared = sharing.recipients_by_day(db, account_id, [day]).get(day, []) if page is not None else []
    return {"date": day, "page": page, "notes": notes, "photos": pictures, "draft": draft, "shared_with": shared,
            "attachments": attached}


def account_entry(db: Session, account_id: int) -> dict[str, Any]:
    """The account as ``me`` names it: the shown name, the moment of the picture, the profile."""
    from ..routers.auth import profile_of

    row = db.get(Account, account_id)
    assert row is not None
    return {"name": row.display_name or row.name, "avatar": row.avatar_at.isoformat() if row.avatar_at else None,
            "profile": app_profile({**profile_of(row.profile), "language": row.language or ""})}


#: What of the profile the app reads and may set (``me.profile``, ``PUT me``).
PROFILE_KEYS = ("timezone", "timezone_source", "language", "goal", "ai", "family", "family_waits", "family_hint",
                "share_mail")


def app_profile(profile: dict[str, Any]) -> dict[str, Any]:
    return {key: profile.get(key) for key in PROFILE_KEYS if key in profile}


def prompts_entry(db: Session, account_id: int, dek: bytes) -> dict[str, Any]:
    """The writing prompts as they are stored (the groups by id, the own questions), not the view with words."""
    choice = prompts.choice_of(db, account_id, dek)
    return {"on": choice["on"], "sets": list(choice["sets"]), "own": [dict(entry) for entry in choice["own"]],
            "day": choice["day"], "shift": choice["shift"]}


def entry(db: Session, account: Account, dek: bytes, kind: str, key: str, seq: int) -> dict[str, Any]:
    """One entry of ``changes`` with what it holds now."""
    out: dict[str, Any] = {"kind": kind, "id": key, "seq": seq}
    if kind == "day":
        data = bundle(db, account.id, dek, key)
        out["gone"] = data is None
        out["data"] = data
    elif kind == "values":
        out["data"] = diary.list_values(db, account.id, dek)
    elif kind == "templates":
        out["data"] = templates.read(db, account.id, dek)
    elif kind == "prompts":
        out["data"] = prompts_entry(db, account.id, dek)
    elif kind == "account":
        out["data"] = account_entry(db, account.id)
    else:
        out["data"] = None
    return out


# --- changes ---------------------------------------------------------------------------------------------------------


def changes(db: Session, account: Account, dek: bytes, since: int, limit: int, *, full: bool) -> dict[str, Any]:
    """The entries of the account above ``since``, oldest first, each once and as it stands now; ``more`` while there
    are others, ``cursor`` the number to go on from (the newest of the account when there are no more). ``full``: the
    pass began at 0 (the app then drops what no entry named)."""
    check_cursor(db, since)
    limit = max(1, min(limit, PAGE_MAX))
    rows = db.execute(select(AppStamp.kind, AppStamp.key, AppStamp.seq)
                      .where(AppStamp.user_id == account.id, AppStamp.seq > since)
                      .order_by(AppStamp.seq, AppStamp.kind, AppStamp.key).limit(limit + 1)).all()
    items: list[dict[str, Any]] = []
    size = 0
    more = False
    last = since
    for index, row in enumerate(rows):
        if index == limit or (items and size >= PAGE_BYTES):
            more = True
            break
        if row.kind not in KINDS:
            continue
        item = entry(db, account, dek, row.kind, row.key, int(row.seq))
        size += len(json.dumps(item, ensure_ascii=False, separators=(",", ":")))
        items.append(item)
        last = int(row.seq)
    # Without more, the last number read is the newest of the account: one stamped since is above it, and the next
    # ``changes`` (or ``wait``) finds it.
    cursor = last if more else max(since, int(rows[-1].seq) if rows else since)
    return {"cursor": cursor, "more": more, "full": full, "items": items}
