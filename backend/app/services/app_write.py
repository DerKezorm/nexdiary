"""What the iPhone and iPad app writes (``/api/app/1``, contract ``vertrag-app1.md`` 5 and 6).

The app writes way by way, like the web, and every way may be sent again: the same id with the same content gives the
same result, nothing twice. Unlike the web it may have written offline for a long time, so a page or a note can meet a
version saved elsewhere meanwhile. A diary has one person, so there is no screen to bring two versions together: the
server decides in one transaction and nothing is lost.

* The version saved last stands (the app's ``edited_at``, at most the server's clock, against ``updated_at``); the other
  becomes a note on the same day (``won`` / ``lost``). Values, tags and the cover alone never conflict: they are laid
  onto what stands, field by field.
* A locked day keeps its page; the app's version becomes a note on that very day (``locked``). This is the one exception
  to the lock, and only the app's way makes it: the web and ``/api/v1`` stay strict (``diary.ensure_open``).
* A page deleted elsewhere stays deleted; the app's version becomes a note (``page_gone``).

A note made here has an id derived from what it holds (UUID v5 of ``nexdiary-conflict|<account>|<day or note id>|
<edited_at>|<part>``), so a request sent again makes none twice. It does not count against the notes of a day, and the
photos its text shows are no longer the text's (``for_text``), so tidying up keeps them.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import bindparam, select, text, update
from sqlalchemy.orm import Session

from ..errors import error
from ..models import Account, Day, Photo, UtcDateTime
from . import diary, feelings, quota, vault

#: Where the ids of the notes made here come from (UUID v5 in this namespace).
CONFLICT_NAMESPACE = uuid.NAMESPACE_URL

MONTHS = {
    "de": ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
           "November", "Dezember"),
    "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"),
    "fr": ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
           "décembre"),
}


def language_of(account: Account) -> str:
    base = (account.language or "").split("-")[0].lower()
    return base if base in ("de", "fr") else "en"


def stamp_of(moment: datetime) -> str:
    """``edited_at`` as it goes into an id: UTC, to the millisecond."""
    return moment.astimezone(UTC).isoformat(timespec="milliseconds")


def capped(moment: datetime) -> datetime:
    """A moment of the device, never later than the server's clock."""
    now = diary.now()
    return min(moment, now)


def _day_words(lang: str, day: str) -> str:
    value = datetime.fromisoformat(day)
    month = MONTHS[lang][value.month - 1]
    if lang == "de":
        return f"{value.day}. {month} {value.year}"
    first = "1er" if lang == "fr" and value.day == 1 else str(value.day)
    return f"{first} {month} {value.year}"


def _moment_words(account: Account, lang: str, moment: datetime) -> str:
    local = moment.astimezone(diary.zone_of(account))
    joint = " à " if lang == "fr" else ", "
    return f"{_day_words(lang, local.date().isoformat())}{joint}{local:%H:%M}"


def conflict_prompt(account: Account, *, what: str, saved: datetime, locked: bool = False) -> str:
    """The line above a note that holds another version of ``what`` (``page`` or ``note``), saved at ``saved``; with
    ``locked``, one that came when its day was locked already."""
    lang = language_of(account)
    if lang == "de":
        thing = "dieser Seite" if what == "page" else "dieser Notiz"
        line = f"Andere Fassung {thing}, gespeichert am {_moment_words(account, lang, saved)}"
        return f"{line}, der Tag war schon verschlossen" if locked else line
    if lang == "fr":
        thing = "cette page" if what == "page" else "cette note"
        line = f"Autre version de {thing}, enregistrée le {_moment_words(account, lang, saved)}"
        return f"{line}, le jour était déjà verrouillé" if locked else line
    thing = "this page" if what == "page" else "this note"
    line = f"Other version of {thing}, saved on {_moment_words(account, lang, saved)}"
    return f"{line}, the day was already locked" if locked else line


def page_as_note(version: dict[str, Any]) -> str:
    """A version of a page as the text of a note: the title, a blank line, the text, a blank line, the tags."""
    tags = " ".join(f"#{tag}" for tag in version.get("tags") or [])
    parts = [str(version.get("title") or "").strip(), str(version.get("text") or "").strip(), tags]
    return "\n\n".join(part for part in parts if part)


def split(value: str, limit: int = diary.NOTE_MAX) -> list[str]:
    """``value`` in pieces of at most ``limit`` characters, cut between paragraphs where it can be."""
    if len(value) <= limit:
        return [value]
    pieces: list[str] = []
    current = ""
    for paragraph in value.split("\n\n"):
        while len(paragraph) > limit:
            if current:
                pieces.append(current)
                current = ""
            pieces.append(paragraph[:limit])
            paragraph = paragraph[limit:]
        joined = f"{current}\n\n{paragraph}" if current else paragraph
        if len(joined) <= limit:
            current = joined
        else:
            pieces.append(current)
            current = paragraph
    if current:
        pieces.append(current)
    return pieces


def conflict_id(account_id: int, source: str, edited: str, part: int) -> str:
    return str(uuid.uuid5(CONFLICT_NAMESPACE, f"nexdiary-conflict|{account_id}|{source}|{edited}|{part}"))


def add_conflict_notes(db: Session, account_id: int, dek: bytes, day: str, body: str, prompt: str, source: str,
                       edited: str) -> list[str]:
    """The notes that keep another version, on ``day`` even when it is locked, past the limit of notes of a day; in
    the caller's transaction (not committed). The same request again makes none twice. The photos the text shows stay
    photos of their day."""
    if not body.strip():
        return []
    pieces = split(body)
    made: list[str] = []
    for part, piece in enumerate(pieces, start=1):
        uid = conflict_id(account_id, source, edited, part)
        line = prompt if len(pieces) == 1 else f"{prompt} ({part}/{len(pieces)})"
        sealed = {
            "text": vault.seal_text(dek, piece, diary._note_aad(account_id, uid, day, "text")),
            "prompt": vault.seal_text(dek, line[:diary.PROMPT_MAX], diary._note_aad(account_id, uid, day, "prompt")),
        }
        inserted = db.execute(
            text(
                "INSERT INTO notes (uid, user_id, date, created_at, text_enc, prompt_enc) "
                "VALUES (:uid, :user, :date, :now, :text, :prompt) ON CONFLICT (user_id, uid) DO NOTHING"
            ).bindparams(bindparam("now", type_=UtcDateTime())),
            {"uid": uid, "user": account_id, "date": day, "now": diary.now(), **sealed},
        )
        if inserted.rowcount == 1:
            quota.check_after_write(db, account_id, sum(len(value) for value in sealed.values()))
        made.append(uid)
    shown = diary.text_photo_ids(body)
    if shown:
        db.execute(update(Photo).where(Photo.user_id == account_id, Photo.uid.in_(shown)).values(for_text=False))
    return made


def notes_of(db: Session, account_id: int, dek: bytes, uids: list[str]) -> list[dict[str, Any]]:
    out = []
    for uid in uids:
        row = diary._note_row(db, account_id, uid)
        if row is not None:
            out.append(diary._note_view(account_id, dek, row))
    return out


def _code(exc: HTTPException) -> str:
    return exc.detail.get("code", "") if isinstance(exc.detail, dict) else ""


# --- A page -----------------------------------------------------------------------------------------------------------


def _committed(db: Session, make: Any) -> list[str]:
    """``make()`` (which writes notes) in a transaction of its own: committed, or nothing of it stays."""
    try:
        made = make()
        db.commit()
    except Exception:
        db.rollback()
        raise
    return made


def save_day(db: Session, account: Account, dek: bytes, day: str, fields: dict[str, Any], base_revision: int,
             edited_at: datetime) -> tuple[str, list[str]]:
    """The app's version of a day (contract 5.1, 6): the outcome and the ids of the notes made. Only the fields sent
    change."""
    patch = diary.clean_day_patch(db, account.id, day, fields)
    for _ in range(diary.CHANGE_TRIES):
        try:
            return _save_day_once(db, account, dek, day, patch, base_revision, edited_at)
        except HTTPException as exc:
            # Saved or locked elsewhere in between: decided again on what stands now.
            if _code(exc) not in ("day_changed", "day_locked"):
                raise
            db.rollback()
    raise error("busy", "nexdiary is busy. Try again in a moment.", 503)


def _save_day_once(db: Session, account: Account, dek: bytes, day: str, patch: dict[str, Any], base_revision: int,
                   edited_at: datetime) -> tuple[str, list[str]]:
    page_sent = "title" in patch or "text" in patch
    edited = capped(edited_at)
    key = stamp_of(edited_at)
    row = db.execute(select(Day.revision, Day.updated_at, Day.locked_at, Day.content_enc)
                     .where(Day.user_id == account.id, Day.date == day)).first()
    standing = diary._readable_content(account.id, dek, day, row.content_enc) if row is not None else None
    if row is not None and standing is None and row.locked_at is None:
        raise error("day_unreadable", "This day cannot be read; it can only be deleted.", 409)
    if standing is not None and diary.merge(standing, patch) == standing:
        return "unchanged", []
    mine = diary.merge(standing or diary.empty_day(), patch)

    def keep(version: dict[str, Any], saved: datetime | None) -> list[str]:
        line = conflict_prompt(account, what="page", saved=saved or edited, locked=saved is None)
        return add_conflict_notes(db, account.id, dek, day, page_as_note(version), line, day, key)

    if row is not None and row.locked_at is not None:
        if not (page_sent or "tags" in patch):
            return "locked", []
        return "locked", _committed(db, lambda: keep(mine, None))
    standing_revision = row.revision if row is not None else -1
    if base_revision == standing_revision or not page_sent:
        diary.change_day(db, account.id, dek, day, lambda content: diary.merge(content, patch),
                         base_revision=base_revision if page_sent else None, discard_draft=page_sent)
        return "saved", []
    if row is None:
        # Deleted elsewhere: that stands, the app's version is kept as a note.
        return "page_gone", _committed(db, lambda: keep(mine, edited))
    made: list[str] = []
    if edited > row.updated_at:
        displaced = standing or diary.empty_day()
        diary.change_day(db, account.id, dek, day, lambda content: diary.merge(content, patch),
                         base_revision=row.revision, discard_draft=True,
                         guard=lambda: made.extend(keep(displaced, row.updated_at)))
        return "won", made
    if "values" not in patch and "feeling" not in patch:
        return "lost", _committed(db, lambda: keep(mine, edited))
    # The ratings and the feeling of the day are laid on all the same: they never conflict.
    ratings = {name: patch[name] for name in ("values", "feeling") if name in patch}
    diary.change_day(db, account.id, dek, day, lambda content: diary.merge(content, ratings),
                     base_revision=row.revision, guard=lambda: made.extend(keep(mine, edited)))
    return "lost", made


# --- A note -----------------------------------------------------------------------------------------------------------


def _locked_at(db: Session, account_id: int, day: str) -> datetime | None:
    return db.scalar(select(Day.locked_at).where(Day.user_id == account_id, Day.date == day))


#: A field the app did not send: it stays as it stands.
KEEP: Any = object()


def _insert_note(db: Session, account_id: int, dek: bytes, uid: str, day: str, note_text: str, prompt: str | None,
                 prompt_id: str | None, photo_id: str | None, created: datetime, locked_ok: bool,
                 feeling: str | None = None) -> bool:
    sealed = {
        "feeling": vault.seal_text(dek, feeling, diary._note_aad(account_id, uid, day, "feeling")) if feeling else None,
        "text": vault.seal_text(dek, note_text, diary._note_aad(account_id, uid, day, "text")),
        "prompt": vault.seal_text(dek, prompt, diary._note_aad(account_id, uid, day, "prompt")) if prompt else None,
        "prompt_ref": vault.seal_text(dek, prompt_id, diary._note_aad(account_id, uid, day, "prompt_ref"))
        if prompt_id else None,
    }
    inserted = db.execute(
        text(
            "INSERT INTO notes (uid, user_id, date, created_at, text_enc, prompt_enc, prompt_ref_enc, photo_id, "
            "feeling_enc) "
            "SELECT :uid, :user, :date, :created, :text, :prompt, :prompt_ref, :photo, :feeling "
            "WHERE (SELECT count(*) FROM notes WHERE user_id = :user AND date = :date) < :limit "
            "AND (:locked_ok OR NOT EXISTS (SELECT 1 FROM days WHERE user_id = :user AND date = :date "
            "AND locked_at IS NOT NULL)) "
            "ON CONFLICT (user_id, uid) DO NOTHING"
        ).bindparams(bindparam("created", type_=UtcDateTime())),
        {"uid": uid, "user": account_id, "date": day, "created": created, "limit": diary.NOTES_PER_DAY,
         "photo": photo_id, "locked_ok": locked_ok, **sealed},
    )
    if inserted.rowcount == 1:
        quota.check_after_write(db, account_id, sum(len(value) for value in sealed.values() if value))
        diary._follow_note(db, account_id, dek, photo_id, day, uid)
        diary._mark_on_note(db, account_id, photo_id)
    return inserted.rowcount == 1


def _rewrite_note(db: Session, account_id: int, dek: bytes, row: Any, view: dict[str, Any], day: str,
                  note_text: str, photo_id: str | None, feeling: Any = KEEP) -> bool:
    """The note onto exactly the state that was read: its text and photo, and with another ``day`` moved there (sealed
    anew; its photo goes along as with ``POST /api/notes/{id}/move``). False when it changed in between."""
    uid = row.uid
    moving = day != row.date
    if moving and view["unreadable"]:
        raise error("note_unreadable", "This note cannot be read.", 409)

    def sealed(column: str, value: str | None) -> bytes | None:
        return vault.seal_text(dek, value, diary._note_aad(account_id, uid, day, column)) if value is not None else None

    values = {
        "to": day, "from": row.date, "user": account_id, "uid": uid, "now": diary.now(), "photo": photo_id,
        "text": sealed("text", note_text), "old_text": row.text_enc, "old_updated": row.updated_at,
        "prompt": sealed("prompt", view["prompt"]) if moving else row.prompt_enc,
        "prompt_ref": sealed("prompt_ref", view["prompt_id"]) if moving else row.prompt_ref_enc,
        "feeling": sealed("feeling", view["feeling"] if feeling is KEEP else feeling)
        if moving or feeling is not KEEP else row.feeling_enc,
        "limit": diary.NOTES_PER_DAY,
    }
    changed = db.execute(
        text(
            "UPDATE notes SET date = :to, text_enc = :text, prompt_enc = :prompt, prompt_ref_enc = :prompt_ref, "
            "feeling_enc = :feeling, photo_id = :photo, updated_at = :now "
            "WHERE user_id = :user AND uid = :uid AND date = :from "
            "AND text_enc = :old_text AND updated_at IS :old_updated "
            "AND NOT EXISTS (SELECT 1 FROM days WHERE user_id = :user AND date IN (:from, :to) "
            "AND locked_at IS NOT NULL) "
            "AND (:from = :to OR (SELECT count(*) FROM notes WHERE user_id = :user AND date = :to) < :limit)"
        ).bindparams(bindparam("now", type_=UtcDateTime()), bindparam("old_updated", type_=UtcDateTime())),
        values,
    )
    if changed.rowcount != 1:
        db.rollback()
        return False
    quota.check_after_write(db, account_id, len(values["text"] or b"") - len(row.text_enc))
    if moving and photo_id is not None and photo_id == row.photo_id:
        diary._move_photo_along(db, account_id, dek, photo_id, row.date, day)
    else:
        diary._follow_note(db, account_id, dek, photo_id, day, uid)
    diary._mark_on_note(db, account_id, photo_id)
    return True


def put_note(db: Session, account: Account, dek: bytes, uid: str, day: str, note_text: str, *,
             prompt: str | None, prompt_id: str | None, photo_id: str | None, created_at: datetime,
             edited_at: datetime, base_updated_at: datetime | None,
             feeling: Any = KEEP) -> tuple[str, bool, list[str]]:
    """A note of the app, made or changed in one way (contract 5.3): the outcome, whether it is new, and the ids of the
    notes made to keep another version. ``feeling``: the id of the feeling named for it, None for none; ``KEEP`` (an
    app that does not send it) leaves the one that stands."""
    if feeling is not KEEP:
        feeling = feelings.check(feeling)
    note_text = diary.clean_text(note_text, diary.NOTE_MAX, "note_too_long")
    photo_id = diary.check_own_photo(db, account.id, photo_id)
    if not note_text and photo_id is None:
        raise error("note_empty", "A note needs a text.", 422)
    edited = capped(edited_at)
    key = stamp_of(edited_at)
    for _ in range(diary.CHANGE_TRIES):
        row = diary._note_row(db, account.id, uid)
        if row is None:
            prompt = diary.clean_line(prompt, diary.PROMPT_MAX, "prompt_too_long") if prompt else None
            if prompt_id is not None and (prompt is None or not diary.PROMPT_ID.match(prompt_id)):
                raise error("invalid_input", "The input is not valid.", 422, fields=["prompt_id"])
            created = capped(created_at)
            locked_at = _locked_at(db, account.id, day)
            # Written offline before the day was locked: it still goes onto it (the one exception to the lock).
            late = locked_at is not None and created < locked_at
            if locked_at is not None and not late:
                raise diary.locked_error()
            try:
                made = _insert_note(db, account.id, dek, uid, day, note_text, prompt, prompt_id, photo_id, created,
                                    late, None if feeling is KEEP else feeling)
                db.commit()
            except Exception:
                db.rollback()
                raise
            if made:
                return ("locked" if late else "saved"), True, []
            if diary._note_row(db, account.id, uid) is not None:
                continue
            diary.ensure_open(db, account.id, day)
            raise error("too_many_notes", "There are as many notes on this day as there may be.", 409,
                        max=diary.NOTES_PER_DAY)
        view = diary._note_view(account.id, dek, row)
        same_feeling = feeling is KEEP or view["feeling"] == feeling
        if (not view["unreadable"] and view["text"] == note_text and row.photo_id == photo_id and row.date == day
                and same_feeling):
            return "unchanged", False, []
        if diary.is_locked(db, account.id, row.date):
            if view["text"] == note_text or not note_text:
                # Only moved, or only its photo: nothing to keep as a note.
                raise diary.locked_error()
            # A change to a note of a locked day becomes a note of its own there.
            try:
                made = add_conflict_notes(db, account.id, dek, row.date, note_text,
                                          conflict_prompt(account, what="note", saved=edited, locked=True), uid, key)
                db.commit()
            except Exception:
                db.rollback()
                raise
            return "locked", False, made
        if day != row.date:
            diary.ensure_open(db, account.id, day)
        base_matches = base_updated_at == row.updated_at
        theirs = row.updated_at or row.created_at
        if base_matches or edited > theirs:
            made = []
            try:
                if not _rewrite_note(db, account.id, dek, row, view, day, note_text, photo_id, feeling):
                    continue
                if not base_matches and view["text"]:
                    made = add_conflict_notes(db, account.id, dek, day, view["text"],
                                              conflict_prompt(account, what="note", saved=theirs), uid, key)
                db.commit()
            except Exception:
                db.rollback()
                raise
            return ("saved" if base_matches else "won"), False, made
        try:
            made = add_conflict_notes(db, account.id, dek, row.date, note_text,
                                      conflict_prompt(account, what="note", saved=edited), uid, key)
            db.commit()
        except Exception:
            db.rollback()
            raise
        return "lost", False, made
    raise error("busy", "nexdiary is busy. Try again in a moment.", 503)


def delete_note(db: Session, account: Account, dek: bytes, uid: str, base_updated_at: datetime | None) -> list[str]:
    """A note of the app gone (contract 5.3): ``409 note_changed`` with the note when it was changed elsewhere after
    ``base_updated_at``, ``409 day_locked`` on a locked day; one that is gone already is no error. The ids of the photos
    whose files go."""
    row = diary._note_row(db, account.id, uid)
    if row is None:
        return []
    diary.ensure_open(db, account.id, row.date)
    if row.updated_at != base_updated_at:
        raise error("note_changed", "This note was changed meanwhile.", 409,
                    note=diary._note_view(account.id, dek, row))
    try:
        return diary.delete_note(db, account.id, dek, uid)
    except HTTPException as exc:
        if _code(exc) == "not_found":
            return []
        raise


def note_photo_locked_ok(db: Session, account_id: int, day: str, created: datetime) -> bool:
    """Whether a photo taken offline at ``created`` may still go onto ``day``: the day is locked, but it came first."""
    locked_at = _locked_at(db, account_id, day)
    return locked_at is not None and capped(created) < locked_at

