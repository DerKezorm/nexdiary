"""What nexdiary does with Immich beyond the shared module (``vendor/neximmich``): the photos of a day, offered as
suggestions where a cover is chosen, and what was uploaded lately, offered on "Today" under "Vorschläge aus Immich".
Both mark the photos already taken for the day (``photo_id``) and ask only the person's own Immich, through the
module's connection (the one address of the operator, the person's own key, every request checked against SSRF).
The person switches them off in their profile (``immich_suggest``).

What a photo keeps of where it came from is a hash keyed with the person's own data key, of the photo of Immich, the
day and what it was taken for (``asset_key``): the same again finds it, nobody else can tell which photo it was. It is
the hash nexdiary kept before the move to the module, so photos taken before are found again.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, date, datetime, timedelta, tzinfo
from datetime import time as daytime
from typing import Any

from sqlalchemy.orm import Session

from ..errors import error
from ..models import Account
from ..vendor import neximmich
from ..vendor.neximmich import browse
from ..vendor.neximmich import link as immich_link
from . import brakes, diary, photos, vault

#: What a photo was taken for: the day (its photos, its cover, a picture in the text) or a note.
DAY = "day"
NOTE = "note"
#: The photos of one day that are suggested, oldest first.
LIMIT = 60


def asset_key(dek: bytes, asset: str, day: str, purpose: str) -> str:
    keyed = hmac.new(dek, b"nexdiary|immich|asset", hashlib.sha256).digest()
    return hmac.new(keyed, f"{asset}|{day}|{purpose}".encode(), hashlib.sha256).hexdigest()


def suggesting(account: Account) -> bool:
    """Whether the person wants the photos of Immich suggested (on unless switched off)."""
    profile = account.profile if isinstance(account.profile, dict) else {}
    return profile.get("immich_suggest") is not False


def _connection(db: Session, account: Account) -> immich_link.Connection:
    from .immich_store import ImmichStore, viewer_of

    if not suggesting(account):
        raise error("immich_suggest_off", "The photos of Immich are not suggested for this account.", 409)
    try:
        return immich_link.usable(ImmichStore(db), viewer_of(account))
    except neximmich.ImmichError as problem:
        raise error(problem.code, problem.message, problem.status, **problem.values) from problem


def _window(day: str, zone: tzinfo) -> tuple[datetime, datetime]:
    first = date.fromisoformat(day)
    start = datetime.combine(first, daytime.min, tzinfo=zone)
    end = datetime.combine(first + timedelta(days=1), daytime.min, tzinfo=zone)
    return start.astimezone(UTC), end.astimezone(UTC)


def _z(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _marked(db: Session, account: Account, day: str, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    dek = vault.dek_for(account.id)
    keys = {entry["id"]: asset_key(dek, entry["id"], day, DAY) for entry in entries}
    taken = photos.taken_from_immich(db, account.id, keys.values())
    return [{**entry, "photo_id": taken.get(keys[entry["id"]])} for entry in entries]


def _call(connection: immich_link.Connection, method: str, path: str, what: str, **sent: Any) -> Any:
    try:
        return connection.json(method, path, what, **sent)
    except neximmich.ImmichError as problem:
        raise error(problem.code, problem.message, problem.status, **problem.values) from problem


def photos_of_day(db: Session, account: Account, day: str) -> dict[str, Any]:
    """The photos Immich has of one day in the person's zone, oldest first, each with the photo taken from it for the
    day, if one was."""
    connection = _connection(db, account)
    brakes.take("immich", account.id)
    zone = diary.zone_of(account)
    start, end = _window(day, zone)
    body = {"takenAfter": _z(start), "takenBefore": _z(end), "type": "IMAGE", "size": LIMIT, "page": 1,
            "order": "asc", "withExif": True, "withDeleted": False}
    data = _call(connection, "POST", "/api/search/metadata", "list", json=body)
    assets = data.get("assets") if isinstance(data, dict) else None
    items = assets.get("items") if isinstance(assets, dict) else None
    if not isinstance(items, list):
        raise error("immich_unreadable", "Immich answered with something nexdiary cannot read.", 502)
    found: list[dict[str, Any]] = []
    for item in items[:LIMIT]:
        shown = browse.entry(item)
        if shown is None or any(entry["id"] == shown["id"] for entry in found):
            continue
        if datetime.fromisoformat(shown["taken_at"]).astimezone(zone).date().isoformat() != day:
            continue
        found.append(shown)
    found.sort(key=lambda entry: entry["taken_at"])
    return {"date": day, "photos": _marked(db, account, day, found),
            "more": bool(assets.get("nextPage")) or len(items) > LIMIT}


def lately(db: Session, account: Account, day: str) -> dict[str, Any]:
    """What was uploaded to Immich lately, newest upload first (the module's "Neu in Immich": Immich often receives a
    phone's photos hours late), each with the photo taken from it for ``day``, if one was."""
    connection = _connection(db, account)
    brakes.take("immich_browse", account.id)
    try:
        found = browse.recent(connection, now=diary.now())
    except neximmich.ImmichError as problem:
        raise error(problem.code, problem.message, problem.status, **problem.values) from problem
    return {"date": day, "photos": _marked(db, account, day, list(found["assets"])), "more": bool(found["more"])}
