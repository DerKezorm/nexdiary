"""The diary over HTTP: notes, days, values and the search, each only for the signed-in person.

A row of another person answers 404, exactly like one that does not exist. The operator has no route here that would
show more than their own diary. Nothing a person wrote reaches the log: no text, no title, no search word.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any, Literal, Self

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..deps import Account, DbSession
from ..errors import error
from ..services import (
    attachments,
    brakes,
    diary,
    family,
    feelings,
    journal,
    photos,
    prompts,
    short_entry,
    streaks,
    vault,
)

router = APIRouter(prefix="/api", tags=["diary"])
logger = logging.getLogger("nexdiary.diary")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoteIn(Strict):
    #: Made by the browser (a UUID): the same note sent twice is kept once.
    id: str = Field(max_length=36)
    text: str = Field(max_length=diary.NOTE_MAX * 4)
    #: Empty: today in the person's time zone.
    date: str = Field(default="", max_length=10)
    prompt: str | None = Field(default=None, max_length=diary.PROMPT_MAX * 4)
    #: Which question the note answers (``schoen.0``, ``own.<hex>``), with ``prompt`` its words as shown.
    prompt_id: str | None = Field(default=None, max_length=32)
    #: One of the person's own photos (``POST /api/photos``); with a photo the text may be empty.
    photo_id: str | None = Field(default=None, max_length=32)
    #: The id of a feeling the person named for the note (``GET /api/feelings``); none when left out.
    feeling: str | None = Field(default=None, max_length=feelings.ID_MAX)


class FeelingIn(Strict):
    #: The id of a feeling (``GET /api/feelings``); null takes it back.
    feeling: str | None = Field(max_length=feelings.ID_MAX)


class NoteChangeIn(Strict):
    text: str = Field(max_length=diary.NOTE_MAX * 4)
    #: Sent: the photo of the note changes (null: none). Not sent: it stays.
    photo_id: str | None = Field(default=None, max_length=32)


class NoteMoveIn(Strict):
    """Exactly one of the two."""

    #: To the day before or the day after the note's own.
    direction: Literal["previous", "next"] | None = None
    #: To this day (YYYY-MM-DD), any a note may be written on.
    date: str | None = Field(default=None, max_length=10)

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.direction is None) == (self.date is None):
            raise ValueError("either direction or date")
        return self


class NotesDeleteIn(Strict):
    date: str = Field(max_length=10)
    #: The notes to delete, each an id of an own note of this day.
    ids: list[Annotated[str, Field(max_length=36)]] = Field(min_length=1, max_length=diary.NOTES_PER_DAY)


class NightIn(Strict):
    #: Which day the notes of this night belong to; the server works out the date itself.
    choice: Literal["yesterday", "today"]


class CoverCropIn(Strict):
    #: The middle of what the cover shows, in per mille of the photo; how far it is zoomed in, in per cent.
    x: int = Field(strict=True, ge=0, le=diary.PERMILLE)
    y: int = Field(strict=True, ge=0, le=diary.PERMILLE)
    zoom: int = Field(strict=True, ge=diary.ZOOM_MIN, le=diary.ZOOM_MAX)


class DayIn(Strict):
    title: str | None = Field(default=None, max_length=diary.TITLE_MAX * 4)
    text: str | None = Field(default=None, max_length=diary.TEXT_MAX * 2)
    tags: list[Annotated[str, Field(max_length=diary.TAG_MAX * 4)]] | None = Field(default=None,
                                                                                  max_length=diary.TAGS_MAX * 2)
    #: Value id to a whole number from 1 to 10; null takes a rating back. Only the values sent change.
    values: dict[Annotated[str, Field(max_length=32)], Any] | None = Field(default=None,
                                                                          max_length=diary.VALUE_DEFS_MAX * 2)
    written_by: Literal["ai", "self"] | None = None
    #: ``illu:<motif>.<time>.<season>`` or ``photo:<id>`` of an own photo; null: the suggestion again.
    cover: str | None = Field(default=None, max_length=diary.COVER_MAX)
    #: The part of a photo cover shown; null: all of it. Kept only with a photo for the cover; a new cover sent without
    #: it starts without one.
    cover_crop: CoverCropIn | None = None
    #: The revision the writer started from (-1: there was no page). Sent, the page is changed only onto exactly
    #: that, else ``day_changed``; and a saved text ends the day's draft.
    base_revision: int | None = Field(default=None, ge=-1)


class DraftIn(Strict):
    title: str | None = Field(default=None, max_length=diary.TITLE_MAX * 4)
    text: str | None = Field(default=None, max_length=diary.TEXT_MAX * 2)
    tags: list[Annotated[str, Field(max_length=diary.TAG_MAX * 4)]] | None = Field(default=None,
                                                                                  max_length=diary.TAGS_MAX * 2)
    cover: str | None = Field(default=None, max_length=diary.COVER_MAX)
    cover_crop: CoverCropIn | None = None
    #: "ai" while the writing began as a suggestion of the AI, and the length it was asked for.
    written_by: Literal["ai", "self"] | None = None
    ai_length: Literal["short", "long"] | None = None
    base_revision: int = Field(ge=-1)


class ShortIn(Strict):
    #: One sentence; it is the text of the page, and its title while it is short.
    text: str = Field(max_length=short_entry.TEXT_MAX * 4)
    #: The title when the sentence is too long for one: the date as the interface writes it.
    title: str = Field(default="", max_length=diary.TITLE_MAX * 4)
    #: The rating of the first value the person rates; null for a person who rates none.
    rating: int | None = Field(default=None, strict=True)
    #: The cover the dialog showed (the suggestion), like ``DayIn.cover``.
    cover: str | None = Field(default=None, max_length=diary.COVER_MAX)


class ValuesOfDayIn(Strict):
    values: dict[Annotated[str, Field(max_length=32)], Any] = Field(max_length=diary.VALUE_DEFS_MAX * 2)


class ValueIn(Strict):
    name: str = Field(max_length=diary.VALUE_NAME_MAX * 4)
    low: str = Field(default="", max_length=diary.VALUE_END_MAX * 4)
    high: str = Field(default="", max_length=diary.VALUE_END_MAX * 4)
    hint: str = Field(default="", max_length=diary.VALUE_HINT_MAX * 4)
    active: bool = True


class ValueChangeIn(Strict):
    name: str | None = Field(default=None, max_length=diary.VALUE_NAME_MAX * 4)
    low: str | None = Field(default=None, max_length=diary.VALUE_END_MAX * 4)
    high: str | None = Field(default=None, max_length=diary.VALUE_END_MAX * 4)
    hint: str | None = Field(default=None, max_length=diary.VALUE_HINT_MAX * 4)
    active: bool | None = None


class OrderIn(Strict):
    ids: list[Annotated[str, Field(max_length=32)]] = Field(max_length=diary.VALUE_DEFS_MAX * 2)


class SearchIn(Strict):
    #: In the body, not in the address: an address ends up in proxy logs and the browser's history.
    q: str = Field(max_length=diary.SEARCH_MAX * 4)


def _language(account: Any, request: Request) -> str:
    """The language the starting values are written in: the account's, else the one the page is shown in, else the
    browser's."""
    from .auth import interface_language

    chosen = account.language or interface_language(request)
    return chosen.split("-")[0].lower()


def _values_ready(db: DbSession, account: Any, request: Request) -> bytes:
    dek = vault.dek_for(account.id)
    diary.ensure_values(db, account, dek, _language(account, request))
    return dek


# --- Today ----------------------------------------------------------------------------------------------------------


@router.get("/today", summary="Today in the person's time zone: its notes, its page, the values, the streak")
def today(request: Request, account: Account, db: DbSession) -> dict[str, Any]:
    """Today, or after midnight the day the person said the night belongs to (``night``): the day their notes go to."""
    dek = _values_ready(db, account, request)
    night = diary.night_of(account)
    day = diary.note_day(account)
    key = day.isoformat()
    series = streaks.state(db, account.id, dek, day, streaks.goal_of(account.profile))
    return {
        "date": key,
        # Between 0:00 and 3:59: which two days the notes may belong to and what the person answered; else inactive.
        "night": night.view() if night else {"active": False},
        "catch_up": diary.catch_up(db, account.id, dek, day),
        "notes": diary.list_notes(db, account.id, dek, key),
        "day": diary.get_day(db, account.id, dek, key),
        # Whether something is begun and not saved: with it (or notes, or a page) the day is no day for "Nur kurz".
        "has_draft": diary.has_draft(db, account.id, key),
        "values": diary.list_values(db, account.id, dek),
        "streak": series["current"],
        # The streak with its unit, the weekly goal, the week so far and the shields in hand.
        "series": series,
        "photos": photos.list_of_day(db, account.id, key),
        # Videos, sounds, PDFs and links of the day, oldest first.
        "attachments": attachments.list_of_day(db, account.id, dek, key),
        # The question of the day (writing prompts); null when the person switched questions off.
        "question": prompts.question_of_day(db, account.id, dek, day, _language(account, request)),
        # The family question of today for whoever joined (``services/family.py``), else null; and whether to tell
        # somebody who has not joined that others take part.
        "family": _family(db, account, request),
        "family_hint": family.hint_due(db, account),
    }


def _family(db: DbSession, account: Any, request: Request) -> dict[str, Any] | None:
    """The family question for "Today": null for whoever has not joined, and never the reason "Today" fails."""
    if not family.taking_part(account.profile):
        return None
    try:
        return family.view(db, account, _language(account, request))
    except HTTPException:
        return None


# --- Notes ----------------------------------------------------------------------------------------------------------


@router.get("/notes", summary="The notes of one day, oldest first")
def notes(account: Account, db: DbSession, date: Annotated[str, Query(max_length=10)]) -> list[dict[str, Any]]:
    day = diary.check_date(account, date)
    return diary.list_notes(db, account.id, vault.dek_for(account.id), day)


@router.post("/notes", summary="Keep a note; the same id twice keeps one")
def add_note(payload: NoteIn, response: Response, account: Account, db: DbSession) -> dict[str, Any]:
    uid = diary.check_new_note_id(payload.id)
    brakes.take("new_note", account.id)
    day = diary.check_date(account, payload.date) if payload.date else diary.note_day(account).isoformat()
    note, new = diary.add_note(db, account.id, vault.dek_for(account.id), uid, day, payload.text, payload.prompt,
                               payload.photo_id, payload.prompt_id, payload.feeling)
    response.status_code = 201 if new else 200
    return note


@router.put("/notes/{note_id}/feeling", summary="Name a feeling for a note; null takes it back")
def put_note_feeling(note_id: str, payload: FeelingIn, account: Account, db: DbSession) -> dict[str, Any]:
    """Not on a locked day."""
    return diary.set_note_feeling(db, account.id, vault.dek_for(account.id), diary.check_note_id(note_id),
                                  payload.feeling)


@router.put("/notes/{note_id}", summary="Change the text of a note")
def change_note(note_id: str, payload: NoteChangeIn, account: Account, db: DbSession) -> dict[str, Any]:
    uid = diary.check_note_id(note_id)
    dek = vault.dek_for(account.id)
    if "photo_id" in payload.model_fields_set:
        return diary.change_note(db, account.id, dek, uid, payload.text, payload.photo_id)
    return diary.change_note(db, account.id, dek, uid, payload.text)


@router.post("/notes/{note_id}/move", summary="Move a note to the day before or the day after its own")
def move_note(note_id: str, payload: NoteMoveIn, account: Account, db: DbSession) -> dict[str, Any]:
    """To the day before or after (``direction``) or to any day a note may be written on (``date``). Not onto a locked
    day or out of one, not into the future. The photo that came with the note goes along."""
    uid = diary.check_note_id(note_id)
    if payload.date is not None:
        return diary.move_note_to(db, account, vault.dek_for(account.id), uid, payload.date)
    assert payload.direction is not None
    return diary.move_note(db, account.id, vault.dek_for(account.id), uid, payload.direction, diary.today_of(account))


@router.post("/notes/delete", summary="Delete several notes of one day; its page stays")
def delete_notes(payload: NotesDeleteIn, account: Account, db: DbSession) -> dict[str, list[str]]:
    """Only the notes named, in one go; ``deleted`` holds those that were there. The photos that came with them go too,
    as when a single note is deleted. ``409 day_locked`` on a locked day."""
    day = diary.check_date(account, payload.date)
    deleted, removed = diary.delete_notes(db, account.id, vault.dek_for(account.id), day, payload.ids)
    photos.remove_files(removed)
    return {"deleted": deleted}


@router.delete("/notes/{note_id}", status_code=204, summary="Delete a note")
def delete_note(note_id: str, account: Account, db: DbSession) -> None:
    """The photo that came with the note goes with it, unless it is the cover of its day, stands in its text or another
    note holds it."""
    removed = diary.delete_note(db, account.id, vault.dek_for(account.id), diary.check_note_id(note_id))
    photos.remove_files(removed)


# --- Days -----------------------------------------------------------------------------------------------------------


@router.get("/days", summary="The own days, newest first: date, title, tags, words, values")
def days(
    account: Account,
    db: DbSession,
    before: Annotated[str, Query(max_length=10)] = "",
    limit: Annotated[int, Query(ge=1, le=diary.DAYS_LIST_MAX)] = 100,
) -> list[dict[str, Any]]:
    if before:
        diary.check_date(account, before)
    return diary.list_days(db, account.id, vault.dek_for(account.id), before=before or None, limit=limit)


@router.get("/days/{date}", summary="The page of one day")
def day(date: str, account: Account, db: DbSession) -> dict[str, Any]:
    key = diary.check_date(account, date)
    dek = vault.dek_for(account.id)
    found = diary.get_day(db, account.id, dek, key)
    if found is None:
        raise error("not_found", "Not found.", 404)
    # The videos, sounds, PDFs and links of the day, oldest first.
    return {**found, "attachments": attachments.list_of_day(db, account.id, dek, key)}


@router.put("/days/{date}", summary="Make or change the page of a day; only the fields sent change")
def put_day(date: str, payload: DayIn, request: Request, account: Account, db: DbSession) -> dict[str, Any]:
    key = diary.check_date(account, date)
    dek = _values_ready(db, account, request)
    if not diary.day_exists(db, account.id, key):
        brakes.take("new_day", account.id)
    dumped = payload.model_dump()
    fields = {name: dumped[name] for name in payload.model_fields_set if name != "base_revision"}
    patch = diary.clean_day_patch(db, account.id, key, fields)
    saved = diary.change_day(db, account.id, dek, key, lambda content: diary.merge(content, patch),
                             base_revision=payload.base_revision,
                             discard_draft=payload.base_revision is not None)
    if "text" in patch or "cover" in patch:
        # A photo deleted on another device while this save was under way leaves no picture behind.
        saved = diary.settle_photos(db, account.id, dek, key, saved)
    if "text" in patch:
        diary.adopt_text_photos(db, account.id, key, saved["text"])
    # The photos taken for the text that nothing holds any more go now, their files after the commit.
    photos.remove_files(diary.tidy_text_photos(db, account.id, dek, key))
    return saved


@router.post("/days/{date}/short", summary="Today's page out of one sentence and the first value: the short entry")
def short(date: str, payload: ShortIn, request: Request, account: Account, db: DbSession) -> dict[str, Any]:
    """Only for today and only on an empty day: no page (``day_written``), no notes and no draft
    (``short_day_not_empty``). Counts as a written day."""
    key = diary.check_date(account, date)
    if key != diary.note_day(account).isoformat():
        raise error("short_only_today", "A short entry is for today only.", 409)
    dek = _values_ready(db, account, request)
    if not diary.day_exists(db, account.id, key):
        brakes.take("new_day", account.id)
    return short_entry.save(db, account.id, dek, key, payload.text, payload.title, payload.rating, payload.cover)


# --- Drafts ---------------------------------------------------------------------------------------------------------


@router.post("/days/{date}/lock", summary="Lock a written day for good: it can never be changed or deleted again")
def lock_day(date: str, account: Account, db: DbSession) -> dict[str, Any]:
    """There is no route that undoes it. Sharing and taking a share back stay possible."""
    key = diary.check_date(account, date)
    found = diary.lock_day(db, account.id, vault.dek_for(account.id), key)
    logger.info("A day was locked")
    return found


@router.get("/days/{date}/draft", summary="What is being written on a day and not saved yet; null when nothing")
def draft(date: str, account: Account, db: DbSession) -> dict[str, Any] | None:
    key = diary.check_date(account, date)
    # No draft is the usual case, not an error: null, so that no browser logs a failed request every time.
    return diary.get_draft(db, account.id, vault.dek_for(account.id), key)


@router.put("/days/{date}/draft", summary="Keep what is being written, while it is written")
def put_draft(date: str, payload: DraftIn, account: Account, db: DbSession) -> dict[str, Any]:
    key = diary.check_date(account, date)
    brakes.take("draft", account.id)
    content = diary.clean_draft(db, account.id, key, payload.model_dump(exclude={"base_revision"}))
    return diary.save_draft(db, account.id, vault.dek_for(account.id), key, content, payload.base_revision)


@router.delete("/days/{date}/draft", status_code=204, summary="Throw away the draft of a day")
def delete_draft(date: str, account: Account, db: DbSession) -> None:
    """The photos taken for its text that nothing else holds go with it."""
    removed = diary.delete_draft(db, account.id, vault.dek_for(account.id), diary.check_date(account, date))
    photos.remove_files(removed)


@router.put("/days/{date}/values", summary="Rate values of a day; null takes a rating back")
def put_values_of_day(date: str, payload: ValuesOfDayIn, request: Request, account: Account,
                      db: DbSession) -> dict[str, Any]:
    key = diary.check_date(account, date)
    dek = _values_ready(db, account, request)
    if not diary.day_exists(db, account.id, key):
        brakes.take("new_day", account.id)
    patch = {"values": diary.check_values(db, account.id, payload.values)}
    return diary.change_day(db, account.id, dek, key, lambda content: diary.merge(content, patch))


@router.put("/days/{date}/feeling", summary="Name a feeling for the whole day; null takes it back")
def put_feeling_of_day(date: str, payload: FeelingIn, account: Account, db: DbSession) -> dict[str, Any]:
    """Like the ratings: apart from writing, on a day with or without a page; not on a locked day."""
    key = diary.check_date(account, date)
    patch = {"feeling": feelings.check(payload.feeling)}
    if not diary.day_exists(db, account.id, key):
        brakes.take("new_day", account.id)
    return diary.change_day(db, account.id, vault.dek_for(account.id), key, lambda content: diary.merge(content, patch))


@router.get("/feelings", summary="The feelings one may name, by their four fields of energy and pleasantness")
def feeling_list(account: Account) -> dict[str, Any]:
    """The ids and words; the interface shows its own words, the app reads the same list."""
    return feelings.catalogue_view()


@router.delete("/days/{date}", status_code=204,
               summary="Delete the page of a day (its notes, photos and attachments stay)")
def delete_day(date: str, account: Account, db: DbSession) -> None:
    """Title, text, tags, ratings and cover go, the shares of the day and its draft with them; the notes, the photos
    and the attachments of the day stay, the pictures taken for the text alone go (also one taken a moment ago).
    Never a locked day."""
    key = diary.check_date(account, date)
    diary.delete_day(db, account.id, key)
    # Without the grace for photos just taken: no page or draft is left that one could be on its way into.
    photos.remove_files(diary.tidy_text_photos(db, account.id, vault.dek_for(account.id), key, grace=False))


# --- Values ---------------------------------------------------------------------------------------------------------


@router.get("/values", summary="The own values, in their order")
def values(request: Request, account: Account, db: DbSession) -> list[dict[str, Any]]:
    return diary.list_values(db, account.id, _values_ready(db, account, request))


@router.post("/values", status_code=201, summary="Add a value of one's own")
def add_value(payload: ValueIn, request: Request, account: Account, db: DbSession) -> dict[str, Any]:
    dek = _values_ready(db, account, request)
    return diary.create_value(db, account.id, dek, payload.model_dump())


@router.put("/values/order", summary="Put the own values in an order; every value once")
def order_values(payload: OrderIn, request: Request, account: Account, db: DbSession) -> list[dict[str, Any]]:
    dek = _values_ready(db, account, request)
    return diary.order_values(db, account.id, dek, payload.ids)


@router.put("/values/{value_id}", summary="Change a value: name, ends, hint, asked or not")
def change_value(value_id: str, payload: ValueChangeIn, request: Request, account: Account,
                 db: DbSession) -> dict[str, Any]:
    dek = _values_ready(db, account, request)
    fields = {name: getattr(payload, name) for name in payload.model_fields_set if getattr(payload, name) is not None}
    return diary.change_value(db, account.id, dek, value_id, fields)


@router.delete("/values/{value_id}", status_code=204, summary="Delete a value (the ratings on past days stay)")
def delete_value(value_id: str, account: Account, db: DbSession) -> None:
    diary.delete_value(db, account.id, value_id)


# --- The night, catching up -----------------------------------------------------------------------------------------


@router.put("/night", summary="Say which day the notes written after midnight belong to, for the rest of the night")
def put_night(payload: NightIn, account: Account, db: DbSession) -> dict[str, Any]:
    """Between 0:00 and 3:59 only (``not_night`` else). Holds for every device of the person until 4:00."""
    return diary.choose_night(db, account, payload.choice).view()


@router.get("/catch-up", summary="Days with notes and without a page in the last sixty days")
def catch_up(account: Account, db: DbSession) -> dict[str, Any]:
    return diary.catch_up(db, account.id, vault.dek_for(account.id), diary.note_day(account))


# --- Search ---------------------------------------------------------------------------------------------------------


@router.post("/search", summary="Search the own titles, texts, tags and notes")
def search(payload: SearchIn, account: Account, db: DbSession) -> dict[str, Any]:
    """The hits, and for every day among them that has a page its entry as the journal lists it (``days``)."""
    with diary.SearchBrake(account.id):
        dek = vault.dek_for(account.id)
        found = diary.search(db, account.id, dek, payload.q)
        dates = list(dict.fromkeys(hit["date"] for hit in found["results"]))
        return {**found, "days": journal.items_for_dates(db, account.id, dek, dates)}
