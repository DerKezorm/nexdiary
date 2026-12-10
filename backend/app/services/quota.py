"""What one person may keep: the operator sets a limit per account (Settings, Accounts, "Storage limit"; the shared
account module 1.1.0; none: no limit; accounts of before and new ones start with the server's "GB per person", plan
E24) over everything
the person has stored: the sealed photo files, the sealed texts of their days, notes, drafts, values, own questions
and templates, the time capsules they sent with their photos, and the attachments of their days (counted as the
bytes that lie in the database or on disk, the seal included). Counted inside the transaction that writes, so two
writes at the same moment cannot pass the limit together: a statement that inserts checks it in its own condition, a
write of a sealed text checks right after (``check_after_write``)."""

from __future__ import annotations

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from ..errors import error
from . import settings_service

GB = 1024**3
MAX_GB = 10_000

#: What a person holds now, in bytes; ``:user`` is the person. Used inside the writing statements.
USED = (
    "((SELECT coalesce(sum(size + preview_size), 0) FROM photos WHERE user_id = :user) + "
    "(SELECT coalesce(sum(length(content_enc)), 0) FROM drafts WHERE user_id = :user) + "
    "(SELECT coalesce(sum(length(content_enc)), 0) FROM days WHERE user_id = :user) + "
    "(SELECT coalesce(sum(length(text_enc) + coalesce(length(prompt_enc), 0) "
    "+ coalesce(length(prompt_ref_enc), 0) + coalesce(length(feeling_enc), 0)), 0) FROM notes WHERE user_id = :user) + "
    "(SELECT coalesce(sum(length(data_enc)), 0) FROM value_defs WHERE user_id = :user) + "
    "(SELECT coalesce(sum(length(content_enc)), 0) FROM writing_prompts WHERE user_id = :user) + "
    "(SELECT coalesce(sum(length(content_enc)), 0) FROM writing_templates WHERE user_id = :user) + "
    "(SELECT coalesce(sum(length(title_enc) + length(text_enc)), 0) FROM capsules WHERE sender_id = :user) + "
    "(SELECT coalesce(sum(capsule_photos.size), 0) FROM capsule_photos JOIN capsules "
    "ON capsules.id = capsule_photos.capsule_id WHERE capsules.sender_id = :user) + "
    "(SELECT coalesce(sum(size + preview_size), 0) FROM capsule_uploads WHERE user_id = :user) + "
    "(SELECT coalesce(sum(size + preview_size + length(meta_enc)), 0) FROM attachments WHERE user_id = :user))"
)


def default_gb(db: Session) -> float:
    """What a new account may keep, in GB; 0: no limit. "Speicher für neue Konten" (``new_account_storage_gb``, plan
    E44) once the operator saved it, before that the server's "GB per person" of before (``storage_per_person_gb``, 5
    from the start)."""
    chosen = settings_service.get(db, "new_account_storage_gb")
    if chosen is None:
        chosen = settings_service.get(db, "storage_per_person_gb")
    try:
        gb = float(chosen or 0)
    except (TypeError, ValueError):
        gb = 0
    return max(0.0, gb)


def default_limit(db: Session) -> int | None:
    """What a new account may keep, in bytes (``default_gb``); None: no limit. Each account keeps its own limit from
    then on."""
    gb = default_gb(db)
    return int(gb * GB) if gb > 0 else None


def apply_to_everyone(db: Session, limit: int | None) -> None:
    """Every account gets ``limit`` as its own (the server's "GB per person" saved through the way of before)."""
    from ..models import Account

    db.execute(update(Account).values(storage_limit=limit))
    db.commit()


def limit_bytes(db: Session, account_id: int) -> int | None:
    """The limit of this account in bytes; None when it has none."""
    from ..models import Account

    limit = db.scalar(select(Account.storage_limit).where(Account.id == account_id))
    return int(limit) if limit is not None else None


def used(db: Session, account_id: int) -> int:
    return int(db.execute(text(f"SELECT {USED}"), {"user": account_id}).scalar() or 0)


def check_after_write(db: Session, account_id: int, growth: int) -> None:
    """Right after a write in the open transaction that made the person's data grow by ``growth`` bytes: when the
    person now holds more than the limit allows, the transaction is rolled back and the write refused. SQLite lets one
    writer in at a time and this one holds the lock from its write on, so no other write lands between the two. A
    write that does not grow anything is never refused, a person above a lowered limit can still shorten a page."""
    if growth <= 0:
        return
    limit = limit_bytes(db, account_id)
    if limit is not None and used(db, account_id) > limit:
        db.rollback()
        raise full(db, limit)


def full(db: Session, limit: int | None) -> Exception:
    """The answer when a write would pass the limit (``max_gb`` as before: the limit in GB)."""
    gb = round((limit or 0) / GB, 3)
    return error("storage_full", "Your storage is full.", 409, max_gb=int(gb) if gb == int(gb) else gb)
