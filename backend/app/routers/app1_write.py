"""What the app writes under ``/api/app/1`` (contract ``vertrag-app1.md`` 5): days, notes, photos, values, templates and
writing prompts, way by way, each one safe to send again. The decisions about versions that met are in
``services/app_write.py``; everything else calls the services the web calls, with the web's rules and errors.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import AwareDatetime, Field
from starlette.concurrency import run_in_threadpool

from ..deps import DbSession
from ..errors import error
from ..services import app_sync, app_write, brakes, diary, feelings, photos, pictures, prompts, vault
from ..services import templates as writing_templates
from .app1 import Shape, Strict, account_of, ready
from .diary import CoverCropIn
from .geraete import Device
from .photos import CACHE, MAX_MB

router = APIRouter(prefix="/api/app/1", tags=["app"])


class DayBundle(Shape):
    date: str
    page: dict[str, Any] | None
    notes: list[dict[str, Any]]
    photos: list[dict[str, Any]]
    draft: dict[str, Any] | None
    shared_with: list[dict[str, Any]]
    attachments: int


class NoteShape(Shape):
    id: str
    date: str
    text: str
    unreadable: bool
    prompt: str | None
    prompt_id: str | None
    photo_id: str | None
    created_at: str
    updated_at: str | None
    #: The id of the feeling the person named for the note (``GET /api/app/1/feelings``), or null.
    feeling: str | None = None


class PhotoShape(Shape):
    id: str
    date: str
    source: str
    width: int
    height: int
    created_at: str
    on_note: bool
    for_text: bool


def bundle_of(db: Any, account_id: int, dek: bytes, day: str) -> dict[str, Any]:
    """The day as ``changes`` gives it; an empty bundle for a day with nothing on it."""
    return app_sync.bundle(db, account_id, dek, day) or {
        "date": day, "page": None, "notes": [], "photos": [], "draft": None, "shared_with": [], "attachments": 0}


# --- Days -------------------------------------------------------------------------------------------------------------


class DayAppIn(Strict):
    title: str | None = Field(default=None, max_length=diary.TITLE_MAX * 4)
    text: str | None = Field(default=None, max_length=diary.TEXT_MAX * 2)
    tags: list[Annotated[str, Field(max_length=diary.TAG_MAX * 4)]] | None = Field(default=None,
                                                                                  max_length=diary.TAGS_MAX * 2)
    values: dict[Annotated[str, Field(max_length=32)], Any] | None = Field(default=None,
                                                                          max_length=diary.VALUE_DEFS_MAX * 2)
    written_by: Literal["ai", "self"] | None = None
    cover: str | None = Field(default=None, max_length=diary.COVER_MAX)
    cover_crop: CoverCropIn | None = None
    #: The feeling named for the whole day (an id of ``GET /api/app/1/feelings``); null takes it back.
    feeling: str | None = Field(default=None, max_length=feelings.ID_MAX)
    #: The revision the app wrote on (-1: there was no page), and when the person last typed on this version.
    base_revision: int = Field(ge=-1)
    edited_at: AwareDatetime


class DayOut(Shape):
    outcome: Literal["saved", "unchanged", "won", "lost", "locked", "page_gone"]
    day: DayBundle
    notes: list[NoteShape]


@router.put("/days/{date}", response_model=DayOut, summary="Write the page of a day; versions that met are kept both")
def put_day(date: str, payload: DayAppIn, caller: Device, request: Request, db: DbSession) -> dict[str, Any]:
    """Only the fields sent change; ``values`` one by one, null takes a rating back. The short entry and a day written
    afterwards are ordinary writes of a day. Outcomes and the rule: contract 5.1 and 6."""
    account = account_of(db, caller)
    key = diary.check_date(account, date)
    dek = ready(db, account, request)
    if not diary.day_exists(db, account.id, key):
        brakes.take("new_day", account.id)
    dumped = payload.model_dump()
    fields = {name: dumped[name] for name in payload.model_fields_set if name not in ("base_revision", "edited_at")}
    outcome, made = app_write.save_day(db, account, dek, key, fields, payload.base_revision, payload.edited_at)
    if outcome in ("saved", "won"):
        saved = diary.get_day(db, account.id, dek, key)
        if saved is not None and ("text" in fields or "cover" in fields):
            saved = diary.settle_photos(db, account.id, dek, key, saved)
        if saved is not None and "text" in fields:
            diary.adopt_text_photos(db, account.id, key, saved["text"])
        photos.remove_files(diary.tidy_text_photos(db, account.id, dek, key))
    return {"outcome": outcome, "day": bundle_of(db, account.id, dek, key),
            "notes": app_write.notes_of(db, account.id, dek, made)}


@router.post("/days/{date}/lock", response_model=DayBundle, summary="Lock a written day for good")
def lock_day(date: str, caller: Device, db: DbSession) -> dict[str, Any]:
    account = account_of(db, caller)
    key = diary.check_date(account, date)
    dek = vault.dek_for(account.id)
    diary.lock_day(db, account.id, dek, key)
    return bundle_of(db, account.id, dek, key)


@router.delete("/days/{date}", status_code=204, summary="Delete the page of a day; its notes and photos stay")
def delete_day(date: str, caller: Device, db: DbSession,
               base_revision: Annotated[int, Query(ge=-1)]) -> None:
    """``409 day_changed`` (with ``revision``) when the page was saved elsewhere after ``base_revision``; a page that is
    gone already is no error."""
    account = account_of(db, caller)
    key = diary.check_date(account, date)
    dek = vault.dek_for(account.id)
    found = diary.get_day(db, account.id, dek, key)
    if found is None:
        return
    diary.ensure_open(db, account.id, key)
    if found["revision"] != base_revision:
        raise error("day_changed", "This day was changed meanwhile.", 409, revision=found["revision"])
    try:
        diary.delete_day(db, account.id, key, revision=base_revision)
    except HTTPException as exc:
        if not (isinstance(exc.detail, dict) and exc.detail.get("code") == "not_found"):
            raise
        standing = diary.get_day(db, account.id, dek, key)
        if standing is not None:
            raise error("day_changed", "This day was changed meanwhile.", 409, revision=standing["revision"]) from exc
    photos.remove_files(diary.tidy_text_photos(db, account.id, dek, key, grace=False))


class DraftShape(Shape):
    title: str
    text: str
    tags: list[str]
    cover: Any = None
    cover_crop: Any = None
    written_by: str | None = None
    ai_length: str | None = None
    base_revision: int | None = None
    updated_at: str
    auto: bool


@router.get("/days/{date}/draft", response_model=DraftShape | None,
            summary="The draft the web keeps of a day; null when none")
def draft(date: str, caller: Device, db: DbSession) -> dict[str, Any] | None:
    account = account_of(db, caller)
    return diary.get_draft(db, account.id, vault.dek_for(account.id), diary.check_date(account, date))


@router.delete("/days/{date}/draft", status_code=204, summary="Throw away the draft the web keeps of a day")
def delete_draft(date: str, caller: Device, db: DbSession) -> None:
    account = account_of(db, caller)
    photos.remove_files(diary.delete_draft(db, account.id, vault.dek_for(account.id),
                                           diary.check_date(account, date)))


class NightAppIn(Strict):
    choice: Literal["yesterday", "today"]


class NightAnswerShape(Shape):
    active: bool
    today: str
    yesterday: str
    choice: str | None = None


@router.put("/night", response_model=NightAnswerShape,
            summary="Which day the notes written after midnight belong to, for the rest of the night")
def put_night(payload: NightAppIn, caller: Device, db: DbSession) -> dict[str, Any]:
    account = account_of(db, caller)
    return diary.choose_night(db, account, payload.choice).view()


# --- Notes ------------------------------------------------------------------------------------------------------------


class NoteAppIn(Strict):
    date: str = Field(max_length=10)
    text: str = Field(max_length=diary.NOTE_MAX * 2)
    prompt: str | None = Field(default=None, max_length=diary.PROMPT_MAX * 4)
    prompt_id: str | None = Field(default=None, max_length=40)
    photo_id: str | None = Field(default=None, max_length=32)
    #: The feeling named for the note (an id of ``GET /api/app/1/feelings``), null for none. Not sent: it stays as it
    #: is (an app that does not know feelings yet).
    feeling: str | None = Field(default=None, max_length=feelings.ID_MAX)
    created_at: AwareDatetime
    edited_at: AwareDatetime
    #: The ``updated_at`` the app changed the note on (null: as it was made).
    base_updated_at: AwareDatetime | None = None


class NoteOut(Shape):
    outcome: Literal["saved", "unchanged", "won", "lost", "locked"]
    note: NoteShape | None
    notes: list[NoteShape]


@router.put("/notes/{note_id}", response_model=NoteOut, summary="Make or change a note under the app's id")
def put_note(note_id: str, payload: NoteAppIn, response: Response, caller: Device, db: DbSession) -> dict[str, Any]:
    """New: ``201``. Another ``date`` moves the note. Outcomes: contract 5.3 and 6."""
    account = account_of(db, caller)
    uid = diary.check_new_note_id(note_id)
    day = diary.check_date(account, payload.date)
    dek = vault.dek_for(account.id)
    if diary._note_row(db, account.id, uid) is None:
        brakes.take("new_note", account.id)
    outcome, new, made = app_write.put_note(
        db, account, dek, uid, day, payload.text, prompt=payload.prompt, prompt_id=payload.prompt_id,
        photo_id=payload.photo_id, created_at=payload.created_at, edited_at=payload.edited_at,
        base_updated_at=payload.base_updated_at,
        feeling=payload.feeling if "feeling" in payload.model_fields_set else app_write.KEEP)
    response.status_code = 201 if new else 200
    note = app_write.notes_of(db, account.id, dek, [uid])
    return {"outcome": outcome, "note": note[0] if note else None,
            "notes": app_write.notes_of(db, account.id, dek, made)}


@router.delete("/notes/{note_id}", status_code=204, summary="Delete a note, unless it was changed elsewhere since")
def delete_note(note_id: str, caller: Device, db: DbSession,
                base_updated_at: Annotated[str, Query(max_length=40)] = "") -> None:
    account = account_of(db, caller)
    uid = diary.check_new_note_id(note_id)
    base: datetime | None = None
    if base_updated_at:
        try:
            base = datetime.fromisoformat(base_updated_at)
        except ValueError as exc:
            raise error("invalid_input", "The input is not valid.", 422, fields=["base_updated_at"]) from exc
        if base.tzinfo is None:
            raise error("invalid_input", "The input is not valid.", 422, fields=["base_updated_at"])
    photos.remove_files(app_write.delete_note(db, account, vault.dek_for(account.id), uid, base))


# --- Photos -----------------------------------------------------------------------------------------------------------


@router.put("/photos/{photo_id}", response_model=PhotoShape, summary="Keep a photo under the app's id")
async def put_photo(
    photo_id: str,
    request: Request,
    response: Response,
    caller: Device,
    db: DbSession,
    date: Annotated[str, Query(max_length=10)],
    created_at: AwareDatetime,
    use: Literal["day", "note", "text"] = "day",
) -> dict[str, Any]:
    """The picture is the body; it is drawn anew as WebP without metadata. The same id again: the photo as it is, the
    body not read. A photo taken offline before its day was locked still goes onto it."""
    account = account_of(db, caller)
    uid = photo_id.lower()
    if len(uid) != 32 or any(char not in "0123456789abcdef" for char in uid):
        raise error("photo_id_invalid", "A photo id is 32 hex characters.", 422)
    key = diary.check_date(account, date)
    upload = photos.app_upload_id(uid)
    found = photos.by_upload(db, account.id, upload)
    if found is not None:
        return found
    if photos.taken(db, uid):
        raise error("photo_id_taken", "This photo id is taken.", 409)
    late = app_write.note_photo_locked_ok(db, account.id, key, created_at)
    if not late:
        diary.ensure_open(db, account.id, key)
    brakes.take("upload", account.id)
    try:
        with pictures.admitted():
            data = await pictures.read_body(request)
            drawn = await run_in_threadpool(photos.draw, data)
    except pictures.PictureError as exc:
        if exc.reason == "size":
            raise error("photo_too_large", "The photo is too large.", 422, max_mb=MAX_MB) from exc
        raise error("photo_not_a_picture", "This is not a photo nexdiary takes.", 422) from exc
    dek = vault.dek_for(account.id)
    moment = app_write.capped(created_at)
    photo, new = await run_in_threadpool(lambda: photos.add(
        db, account.id, dek, key, upload, drawn, moment, use == "note", for_text=use == "text", uid=uid,
        locked_ok=late))
    response.status_code = 201 if new else 200
    return photo


@router.get("/photos/{photo_id}", summary="A photo (WebP)")
def photo(photo_id: str, caller: Device, db: DbSession) -> Response:
    return _picture(db, caller, photo_id, preview=False)


@router.get("/photos/{photo_id}/preview", summary="The smaller copy of a photo (WebP)")
def preview(photo_id: str, caller: Device, db: DbSession) -> Response:
    return _picture(db, caller, photo_id, preview=True)


def _picture(db: Any, caller: Any, photo_id: str, *, preview: bool) -> Response:
    account = account_of(db, caller)
    data = photos.read(db, account.id, vault.dek_for(account.id), photos.check_id(photo_id), preview)
    return Response(data, media_type="image/webp", headers={"Cache-Control": CACHE, "Content-Disposition": "inline"})


@router.delete("/photos/{photo_id}", status_code=204, summary="Delete a photo and every place it shows")
def delete_photo(photo_id: str, caller: Device, db: DbSession) -> None:
    """``409 day_locked`` when that would change a locked day; one that is gone already is no error."""
    account = account_of(db, caller)
    try:
        photos.remove(db, account.id, vault.dek_for(account.id), photos.check_id(photo_id))
    except HTTPException as exc:
        if not (isinstance(exc.detail, dict) and exc.detail.get("code") == "not_found"):
            raise


# --- Values -----------------------------------------------------------------------------------------------------------


class ValueAppIn(Strict):
    name: str | None = Field(default=None, max_length=diary.VALUE_NAME_MAX * 4)
    low: str | None = Field(default=None, max_length=diary.VALUE_END_MAX * 4)
    high: str | None = Field(default=None, max_length=diary.VALUE_END_MAX * 4)
    hint: str | None = Field(default=None, max_length=diary.VALUE_HINT_MAX * 4)
    active: bool | None = None


class ValueShape(Shape):
    id: str
    name: str
    low: str
    high: str
    hint: str
    active: bool
    position: int
    unreadable: bool


class OrderAppIn(Strict):
    ids: list[Annotated[str, Field(max_length=32)]] = Field(max_length=diary.VALUE_DEFS_MAX * 2)


@router.put("/values/order", response_model=list[ValueShape], summary="The own values in this order; each once")
def order_values(payload: OrderAppIn, caller: Device, request: Request, db: DbSession) -> list[dict[str, Any]]:
    account = account_of(db, caller)
    return diary.order_values(db, account.id, ready(db, account, request), payload.ids)


@router.put("/values/{value_id}", response_model=ValueShape, summary="Make or change a value under the app's id")
def put_value(value_id: str, payload: ValueAppIn, response: Response, caller: Device, request: Request,
              db: DbSession) -> dict[str, Any]:
    """New: ``201``, at the end. Otherwise only the fields sent change."""
    account = account_of(db, caller)
    uid = value_id.lower()
    if not diary.VALUE_ID.match(uid):
        raise error("value_id_invalid", "A value id is 16 to 32 hex characters.", 422)
    dek = ready(db, account, request)
    fields = {name: getattr(payload, name) for name in payload.model_fields_set if getattr(payload, name) is not None}
    if any(entry["id"] == uid for entry in diary.list_values(db, account.id, dek)):
        return diary.change_value(db, account.id, dek, uid, fields)
    made = diary.create_value(db, account.id, dek, fields, uid=uid)
    response.status_code = 201
    return made


@router.delete("/values/{value_id}", status_code=204, summary="Delete a value; the ratings on past days stay")
def delete_value(value_id: str, caller: Device, db: DbSession) -> None:
    account = account_of(db, caller)
    try:
        diary.delete_value(db, account.id, value_id.lower())
    except HTTPException as exc:
        if not (isinstance(exc.detail, dict) and exc.detail.get("code") == "not_found"):
            raise


# --- Templates and writing prompts ------------------------------------------------------------------------------------


class TemplatesAppIn(Strict):
    templates: list[dict[str, Any]] = Field(max_length=writing_templates.MAX_TEMPLATES * 2)
    default: str | None = Field(default=None, max_length=12)
    revision: int = Field(ge=writing_templates.NO_ROW)


class TemplatesShape(Shape):
    templates: list[dict[str, Any]]
    default: str | None
    revision: int


@router.put("/templates", response_model=TemplatesShape, summary="Replace the own templates onto their revision")
def put_templates(payload: TemplatesAppIn, caller: Device, db: DbSession) -> dict[str, Any]:
    """As ``PUT /api/templates``; a new template may bring an id the app made (12 hex)."""
    account = account_of(db, caller)
    return writing_templates.save(db, account.id, vault.dek_for(account.id), payload.templates, payload.default,
                          payload.revision, app_ids=True)


class PromptsShape(Shape):
    on: bool
    sets: list[str]
    own: list[dict[str, Any]]
    day: str | None
    shift: int


class OnAppIn(Strict):
    on: bool


class QuestionAppIn(Strict):
    text: str = Field(max_length=prompts.QUESTION_MAX * 4)


class ShiftAppIn(Strict):
    date: str = Field(max_length=10)
    shift: int = Field(ge=0, le=10_000)


def _prompts(db: Any, account_id: int) -> dict[str, Any]:
    return app_sync.prompts_entry(db, account_id, vault.dek_for(account_id))


@router.put("/prompts", response_model=PromptsShape, summary="Writing prompts on or off")
def put_prompts(payload: OnAppIn, caller: Device, db: DbSession) -> dict[str, Any]:
    account = account_of(db, caller)
    prompts.switch(db, account.id, vault.dek_for(account.id), payload.on)
    return _prompts(db, account.id)


@router.put("/prompts/shift", response_model=PromptsShape, summary="How often the question of a day was moved on")
def put_shift(payload: ShiftAppIn, caller: Device, db: DbSession) -> dict[str, Any]:
    account = account_of(db, caller)
    key = diary.check_date(account, payload.date)
    prompts.set_shift(db, account.id, vault.dek_for(account.id), key, payload.shift)
    return _prompts(db, account.id)


@router.put("/prompts/sets/{set_id}", response_model=PromptsShape, summary="One group of questions on or off")
def put_set(set_id: str, payload: OnAppIn, caller: Device, db: DbSession) -> dict[str, Any]:
    account = account_of(db, caller)
    prompts.switch_set(db, account.id, vault.dek_for(account.id), set_id, payload.on)
    return _prompts(db, account.id)


@router.put("/prompts/own/{question_id}", response_model=PromptsShape, summary="An own question under the app's id")
def put_own(question_id: str, payload: QuestionAppIn, caller: Device, db: DbSession) -> dict[str, Any]:
    account = account_of(db, caller)
    prompts.put_own(db, account.id, vault.dek_for(account.id), question_id, payload.text)
    return _prompts(db, account.id)


@router.delete("/prompts/own/{question_id}", response_model=PromptsShape, summary="An own question gone")
def delete_own(question_id: str, caller: Device, db: DbSession) -> dict[str, Any]:
    account = account_of(db, caller)
    prompts.remove_own(db, account.id, vault.dek_for(account.id), question_id)
    return _prompts(db, account.id)


#: The addresses of this part of the surface (``app1.PROMISED`` takes them in).
PROMISED = (
    "/api/app/1/days/{date}",
    "/api/app/1/days/{date}/lock",
    "/api/app/1/days/{date}/draft",
    "/api/app/1/night",
    "/api/app/1/notes/{note_id}",
    "/api/app/1/photos/{photo_id}",
    "/api/app/1/photos/{photo_id}/preview",
    "/api/app/1/values/order",
    "/api/app/1/values/{value_id}",
    "/api/app/1/templates",
    "/api/app/1/prompts",
    "/api/app/1/prompts/shift",
    "/api/app/1/prompts/sets/{set_id}",
    "/api/app/1/prompts/own/{question_id}",
)
