"""The surface of the iPhone and iPad app, ``/api/app/1`` (contract ``vertrag-app1.md`` in the notes of nexdiary-ios).

Every route here takes a paired device's key (``Authorization: Bearer ndd_…``, module geraete, ``routers/geraete.py``);
the module answers for a key that does not open (``device_disconnected``, ``account_blocked``, ``app_disabled`` …).
The account is the device's, and nothing else: what it may not see does not exist (``404 not_found``).

While ``app/1`` stands in the address, things are only added; what breaks becomes ``/api/app/2``. ``PROMISED`` names
every address, ``tests/app1_contract.json`` keeps the fields of every answer (``tests/test_app1_contract.py``).
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from .. import __version__
from ..db import SessionLocal
from ..deps import DbSession
from ..errors import error
from ..models import Account as AccountRow
from ..services import ai, app_sync, diary, geraete, quota, vault
from ..vendor.nexgeraete import api as geraete_api
from .auth import apply_preferences, interface_language, profile_of
from .geraete import Device, features

router = APIRouter(prefix="/api/app/1", tags=["app"])

#: How long ``wait`` holds a request open at most, and how often it looks meanwhile.
WAIT_SECONDS = 25.0
WAIT_STEP = 1.0


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Shape(BaseModel):
    """The form of an answer, for the contract test: the fields named are promised, others may come along."""

    model_config = ConfigDict(extra="allow")


# --- Who asks ---------------------------------------------------------------------------------------------------------


def account_of(db: Any, caller: Any) -> AccountRow:
    """The account of the paired device, as the session of the web would give it."""
    row = db.get(AccountRow, int(caller.holder.id))
    if row is None or row.out:
        raise error("account_blocked", "This account cannot be used.", 401)
    return row


def language_of(account: AccountRow, request: Request) -> str:
    """The account's language, else the one the app asks in."""
    chosen = account.language or interface_language(request) or "en"
    return chosen.split("-")[0].lower()


def ready(db: Any, account: AccountRow, request: Request) -> bytes:
    """The data key of the account, with its starting values laid out once (as the web's ``/api/today`` does)."""
    dek = vault.dek_for(account.id)
    diary.ensure_values(db, account, dek, language_of(account, request))
    return dek


# --- me ---------------------------------------------------------------------------------------------------------------

#: What the app checks before it sends (contract 2).
LIMITS = {
    "note_chars": diary.NOTE_MAX, "notes_per_day": diary.NOTES_PER_DAY, "title_chars": diary.TITLE_MAX,
    "text_chars": diary.TEXT_MAX, "tags": diary.TAGS_MAX, "tag_chars": diary.TAG_MAX, "values": diary.VALUE_DEFS_MAX,
    "value_name_chars": diary.VALUE_NAME_MAX, "photos_per_day": 100, "photo_mb": 20, "templates": 20,
    "template_sections": 12, "own_questions": 50, "short_chars": 280, "changes_page": app_sync.PAGE,
    "wait_seconds": int(WAIT_SECONDS), "capsule_title_chars": 200, "capsule_text_chars": 50000,
    "family_answer_chars": 500,
}


class AccountShape(Shape):
    id: int
    name: str
    login: str
    email: str
    avatar: str | None
    operator: bool


class DeviceShape(Shape):
    id: int
    name: str
    kind: str


class NightShape(Shape):
    active: bool


class ProfileShape(Shape):
    timezone: str
    timezone_source: str
    language: str
    goal: int
    ai: bool
    family: bool
    family_waits: bool
    family_hint: bool
    share_mail: bool


class AiShape(Shape):
    provider: str
    to: str
    model: str
    mine: bool
    allowed: bool
    auto_allowed: bool
    followups: int
    available: bool


class StorageShape(Shape):
    used: int
    limit: int | None


class LimitsShape(Shape):
    note_chars: int
    notes_per_day: int
    title_chars: int
    text_chars: int
    tags: int
    tag_chars: int
    values: int
    value_name_chars: int
    photos_per_day: int
    photo_mb: int
    templates: int
    template_sections: int
    own_questions: int
    short_chars: int
    changes_page: int
    wait_seconds: int
    capsule_title_chars: int
    capsule_text_chars: int
    family_answer_chars: int


class MeOut(Shape):
    account: AccountShape
    device: DeviceShape
    server_id: str
    version: str
    features: list[str]
    time_zone: str
    today: str
    note_day: str
    night: NightShape
    profile: ProfileShape
    ai: AiShape
    storage: StorageShape
    limits: LimitsShape


def ai_state(db: Any, account: AccountRow) -> dict[str, Any]:
    return ai.state(db, bool(profile_of(account.profile)["ai"]), bool(account.ai_allowed), account.id)


def me_answer(db: Any, caller: Any, account: AccountRow) -> dict[str, Any]:
    profile = profile_of(account.profile)
    fields = geraete_api.me_fields(geraete.CONFIG, caller)
    fields["account"]["avatar"] = account.avatar_at.isoformat() if account.avatar_at else None
    night = diary.night_of(account)
    return {
        **fields,
        "version": __version__,
        "features": features(),
        # The person's own time zone (the days of the diary are calendar days in it); empty: the server's.
        "time_zone": profile["timezone"],
        "today": diary.today_of(account).isoformat(),
        "note_day": diary.note_day(account).isoformat(),
        "night": night.view() if night else {"active": False},
        "profile": app_sync.app_profile({**profile, "language": account.language or ""}),
        "ai": ai_state(db, account),
        "storage": {"used": quota.used(db, account.id), "limit": quota.limit_bytes(db, account.id)},
        "limits": LIMITS,
    }


@router.get("/me", response_model=MeOut, summary="The paired device's account, its diary settings, this server")
def me(caller: Device, request: Request, db: DbSession) -> dict[str, Any]:
    account = account_of(db, caller)
    ready(db, account, request)
    return me_answer(db, caller, account)


class MeIn(Strict):
    #: An IANA name; the app sends the zone of the device with ``timezone_source: "browser"`` ("automatic"), which
    #: leaves a zone the person chose (``manual``) as it is.
    timezone: str | None = Field(default=None, max_length=64)
    timezone_source: str | None = Field(default=None, max_length=16)
    goal: int | None = None
    ai: bool | None = None
    family: bool | None = None
    family_hint: bool | None = None
    share_mail: bool | None = None


@router.put("/me", response_model=MeOut, summary="Change the own profile choices; only the values sent change")
def put_me(payload: MeIn, caller: Device, db: DbSession) -> dict[str, Any]:
    """The rules of ``PUT /api/me/preferences``: ``422 bad_preference`` with ``field``; ``family: false`` takes the
    answers of the family question along."""
    account = account_of(db, caller)
    sent = {name: getattr(payload, name) for name in payload.model_fields_set}
    apply_preferences(db, account, sent)
    db.refresh(account)
    return me_answer(db, caller, account)


# --- changes and wait -------------------------------------------------------------------------------------------------

Cursor = Annotated[int, Query(ge=0, le=2**62)]

#: The device whose pass began at 0 and the cursor its last page ended on: the next page of that pass is ``full`` too.
#: Held in the process only; after a restart the rest of a pass comes without ``full`` and the app simply keeps what
#: no entry named until its next full pass.
_passes: dict[int, int] = {}
_passes_lock = threading.Lock()


class ChangeShape(Shape):
    kind: str
    id: str
    seq: int
    gone: bool | None = None
    data: Any = None


class ChangesOut(Shape):
    cursor: int
    more: bool
    full: bool
    items: list[ChangeShape]


@router.get("/changes", response_model=ChangesOut, response_model_exclude_unset=True,
            summary="Every day and collection of the account that changed after the cursor; 0 is everything")
def changes(caller: Device, request: Request, db: DbSession, since: Cursor = 0,
            limit: Annotated[int, Query(ge=1, le=app_sync.PAGE_MAX)] = app_sync.PAGE) -> dict[str, Any]:
    """``410 cursor_expired`` after a restore: the app asks again from 0."""
    account = account_of(db, caller)
    dek = ready(db, account, request)
    device = int(caller.device.id)
    with _passes_lock:
        full = since == 0 or _passes.get(device) == since
    answer = app_sync.changes(db, account, dek, since, limit, full=full)
    with _passes_lock:
        if full and answer["more"]:
            _passes[device] = answer["cursor"]
        else:
            _passes.pop(device, None)
    return answer


class CursorOut(Shape):
    cursor: int


def _look(account_id: int, cursor: int) -> int | None:
    with SessionLocal() as db:
        app_sync.check_cursor(db, cursor)
        return app_sync.changed_since(db, account_id, cursor)


@router.get("/wait", response_model=CursorOut,
            summary="Answers as soon as something of the account changed after the cursor, at the latest after 25 s")
async def wait(caller: Device, request: Request, cursor: Cursor = 0) -> dict[str, int]:
    """No connection to the database is held while waiting: it looks once a second, each time anew."""
    account_id = int(caller.holder.id)
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        found = await asyncio.to_thread(_look, account_id, cursor)
        if found is not None:
            return {"cursor": found}
        left = deadline - time.monotonic()
        if left <= 0 or await request.is_disconnected():
            return {"cursor": cursor}
        await asyncio.sleep(min(WAIT_STEP, left))


#: Every address of the app's surface (``tests/test_app1_contract.py``): the module's and nexdiary's own.
PROMISED = (
    # Module geraete.
    "/api/app/1/hello",
    "/api/app/1/pairing/{pairing_id}/key",
    "/api/app/1/pairing/code",
    "/api/app/1/devices",
    "/api/app/1/devices/{device_id}",
    "/api/app/1/device",
    "/api/app/1/push",
    "/api/app/1/push/kinds",
    # nexdiary.
    "/api/app/1/me",
    "/api/app/1/changes",
    "/api/app/1/wait",
)
