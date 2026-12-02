"""The shared module immich (``vendor/neximmich``, since 0.15.0) over nexdiary's own tables and settings: "Aus Immich"
wherever a photo comes to a day, a note, the text of the page or its cover.

- **The operator's settings** are ``immich_allowed`` (off on a new server) and ``immich_address``, the one address of
  the Immich of this server; the right per account is ``Account.immich_allowed`` (konten, on until the operator takes
  it). An account blocked or deleted meanwhile reaches no Immich, not even with a request already on its way in
  (``hold``, from ``KontenStore.on_shut_out``).
- **A person's connection** lies in ``immich_links`` as before, sealed with the person's own data key (``vault``), now
  in the module's form. The key never goes back to the browser, never into the log.
- **What nexdiary takes:** photos only, as the original (decisions 7 and 8), up to the size of an upload
  (``pictures.MAX_BYTES``); a larger one as Immich's large picture (immich 0.1.3, ``preview_over_limit``, B37). A
  photo taken goes the way of an upload (``photos.add``): drawn anew with nothing but its
  pixels and sealed, counted against the photos of the day and the person's storage, refused on a locked day. An
  original nexdiary cannot draw (a RAW file) is taken from the large picture Immich made of it, as before. The same
  photo taken again for the same day and the same purpose is the photo that stands (``immich_days.asset_key``, the
  keyed hash of before, so photos taken before the move are found again).

``target`` is what the page sends along: ``{"date": "YYYY-MM-DD", "note": false, "text": false}``, the day the photo
belongs to, and whether it is for a note (it goes with the notes, never with the photos of the day) or for a picture in
the text (it goes again when nothing holds it). Without ``date`` the day of a new note. The answer is the photo as
``POST /api/days/{date}/photos`` gives it.

**The move from nexdiary's own Immich (0.14.0 and before)** happens once at the start (``migrate``): the list of
allowed hosts becomes the one address (the address of the connections that lie on an allowed host, else the one host
with https), each connection is sealed again in the module's form with the rights still unknown, and the choice
"Fotos des Tages vorschlagen" goes into the profile (``immich_suggest``). The first time the person's card is read,
the kept key is asked once which rights it has (``refresh_moved``).
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import threading
from collections import Counter
from collections.abc import Iterator
from datetime import UTC
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import error
from ..models import OPERATOR, Account, ImmichLink, utcnow
from ..vendor import neximmich
from ..vendor.neximmich import link as immich_link
from . import brakes, diary, immich_days, photos, pictures, settings_service, vault

logger = logging.getLogger("nexdiary.immich")

#: What nexdiary takes from Immich: photos, the original, no people. A photo whose original is larger than an upload may
#: be comes as Immich's large picture (immich 0.1.3, B37): nexdiary draws every photo at 2560 px at most anyway
#: (``photos.EDGE``), the limit is only what it reads in, as before the move.
CONFIG = neximmich.AppConfig(app_name="nexdiary", accepts=("image",), forms=("original",), people=False,
                             preview_over_limit=True, logger_name="nexdiary.immich")

#: Accounts blocked or deleted meanwhile (``KontenStore.on_shut_out``): no request to their Immich any more.
_held: set[int] = set()
_held_lock = threading.Lock()


def configure() -> None:
    neximmich.configure(CONFIG)


def hold(account_id: int) -> None:
    with _held_lock:
        _held.add(int(account_id))


def release(account_id: int) -> None:
    with _held_lock:
        _held.discard(int(account_id))


def forget() -> None:
    with _held_lock:
        _held.clear()
    neximmich.client.forget()


def _aad(account_id: int) -> bytes:
    return vault.aad(account_id, "immich_links", "content", str(int(account_id)))


def _target(account: Account, target: dict[str, Any]) -> tuple[str, bool, bool]:
    """The day and the purpose the page names: a day the diary may hold (a new note's day without one), and at most one
    of note and text."""
    note, text = target.get("note", False), target.get("text", False)
    if not isinstance(note, bool) or not isinstance(text, bool) or (note and text):
        raise error("invalid_input", "The input is not valid.", 422, fields=["target"])
    day = target.get("date") or ""
    if not isinstance(day, str):
        raise error("date_invalid", "Not a date of the form YYYY-MM-DD.", 422)
    return (diary.check_date(account, day) if day else diary.note_day(account).isoformat()), note, text


class ImmichStore:
    """``neximmich.Store`` over nexdiary's tables, bound to one session."""

    def __init__(self, db: Session) -> None:
        self.db = db

    # --- The operator ---------------------------------------------------------------------------------------------

    def settings(self) -> neximmich.Settings:
        values = settings_service.get_all(self.db)
        return neximmich.Settings(address=str(values.get("immich_address") or ""),
                                  allowed=bool(values.get("immich_allowed")))

    def save_settings(self, settings: neximmich.Settings) -> None:
        settings_service.save(self.db, {"immich_address": settings.address, "immich_allowed": settings.allowed},
                              commit=False)
        logger.info("The operator changed Immich")

    def allowed(self, account: Any) -> bool:
        with _held_lock:
            if int(account) in _held:
                return False
        return bool(self.db.scalar(select(Account.immich_allowed).where(Account.id == account)))

    # --- The person's connection ----------------------------------------------------------------------------------

    def link(self, account: Any) -> str | None:
        sealed = self.db.scalar(select(ImmichLink.content_enc).where(ImmichLink.user_id == account))
        return base64.b64encode(sealed).decode("ascii") if sealed else None

    def save_link(self, account: Any, sealed: str) -> None:
        content = base64.b64decode(sealed)
        row = self.db.get(ImmichLink, account)
        if row is None:
            self.db.add(ImmichLink(user_id=account, content_enc=content, updated_at=utcnow()))
        else:
            row.content_enc, row.updated_at = content, utcnow()
        self.db.flush()

    def remove_link(self, account: Any) -> None:
        row = self.db.get(ImmichLink, account)
        if row is not None:
            self.db.delete(row)
            self.db.flush()

    def links(self) -> int:
        return int(self.db.scalar(select(func.count()).select_from(ImmichLink)) or 0)

    def seal(self, account: Any, text: str) -> str:
        sealed = vault.seal_text(vault.dek_for(int(account)), text, _aad(int(account)))
        return base64.b64encode(sealed).decode("ascii")

    def unseal(self, account: Any, sealed: str) -> str:
        try:
            return vault.open_text(vault.dek_for(int(account)), base64.b64decode(sealed), _aad(int(account)))
        except (vault.SealError, binascii.Error, ValueError):
            logger.warning("A sealed value did not open table=immich_links")
            return ""

    def time_zone(self, account: Any) -> str:
        row = self.db.get(Account, account)
        profile = row.profile if row is not None and isinstance(row.profile, dict) else {}
        zone = profile.get("timezone")
        return zone if diary.valid_time_zone(zone) else ""

    # --- Taking a photo -------------------------------------------------------------------------------------------

    def limit(self, viewer: neximmich.Viewer) -> int | None:
        # The size of a photo uploaded (``POST /api/days/{date}/photos``).
        return pictures.MAX_BYTES

    def _account(self, viewer: neximmich.Viewer) -> Account:
        row = self.db.get(Account, viewer.id)
        if row is None:
            raise error("not_found", "Not found.", 404)
        return row

    def admit(self, viewer: neximmich.Viewer, target: dict[str, Any], name: str, size: int | None) -> None:
        """Before anything is fetched (B16): a day the diary may hold and that is not locked, and the brake of an
        upload, so that nothing is loaded from Immich in vain."""
        day, _note, _text = _target(self._account(viewer), target)
        diary.ensure_open(self.db, int(viewer.id), day)
        brakes.take("upload", int(viewer.id))

    def take(self, viewer: neximmich.Viewer, fetched: neximmich.Fetched, target: dict[str, Any]) -> dict[str, Any]:
        """The way of an upload for a photo at hand (B30): drawn anew and sealed for the day."""
        account = self._account(viewer)
        day, note, text = _target(account, target)
        dek = vault.dek_for(account.id)
        key = immich_days.asset_key(dek, fetched.asset, day, immich_days.NOTE if note else immich_days.DAY)
        existing = photos.by_asset(self.db, account.id, key)
        if existing is not None:
            return existing if text else photos.chosen(self.db, account.id, existing)
        with pictures.admitted():
            try:
                drawn = photos.draw(fetched.read())
            except pictures.PictureError:
                drawn = self._from_preview(viewer, fetched.asset)
        photo, _new = photos.add(self.db, account.id, dek, day, None, drawn, diary.now(), note, source="immich",
                                 asset_key=key, for_text=text)
        return photo

    def _from_preview(self, viewer: neximmich.Viewer, asset: str) -> Any:
        """An original nexdiary does not draw (a RAW file): the large picture Immich made of it, as before the move."""
        connection = immich_link.usable(self, viewer)
        answer = connection.call("GET", f"/api/assets/{asset}/thumbnail", "preview",
                                 seconds=neximmich.client.JSON_SECONDS, limit=neximmich.fetch.MAX_PREVIEW,
                                 params={"size": "preview"})
        try:
            return photos.draw(answer.content)
        except pictures.PictureError as exc:
            raise error("immich_not_a_picture", "This is not a photo nexdiary can take.", 422) from exc

    def commit(self) -> None:
        self.db.commit()


def request_store() -> Iterator[ImmichStore]:
    """The dependency of the module's routes: a store over a session of its own."""
    from ..db import SessionLocal

    with SessionLocal() as db:
        yield ImmichStore(db)


def viewer_of(account: Account) -> neximmich.Viewer:
    return neximmich.Viewer(id=account.id, operator=account.role == OPERATOR,
                            language=account.language or account.browser_language or "")


# --- After the move -------------------------------------------------------------------------------------------------


def refresh_moved(account: Account) -> None:
    """A connection brought over from nexdiary's own Immich does not know its rights yet (``rights`` empty): the first
    time the card is read, Immich is asked once with the kept key (the module's "Prüfen"). Unreachable now: asked again
    at the next reading. A key that lacks a right the module needs shows "Abgelehnt" with the right named."""
    from ..db import SessionLocal

    with SessionLocal() as db:
        store = ImmichStore(db)
        viewer = viewer_of(account)
        found = immich_link.load(store, account.id)
        settings = store.settings()
        if (found is None or found.rights or not found.key or not settings.allowed
                or found.address != settings.address or not store.allowed(account.id)):
            return
        try:
            immich_link.check(store, viewer)
        except (neximmich.ImmichError, HTTPException):
            logger.info("A connection brought over could not be checked yet")


def _entries(hosts: Any) -> list[tuple[str, int | None]]:
    """The operator's list of before (``host`` or ``host:port`` per line), as hosts and ports."""
    found: list[tuple[str, int | None]] = []
    for line in hosts if isinstance(hosts, list) else []:
        text = str(line).strip()
        if not text:
            continue
        try:
            parts = urlsplit(f"//{text}")
            host, port = neximmich.client.normal_host(parts.hostname or ""), parts.port
        except ValueError:
            continue
        found.append((host, port))
    return found


def _on_list(url: str, entries: list[tuple[str, int | None]]) -> bool:
    try:
        parts = urlsplit(url)
        host = neximmich.client.normal_host(parts.hostname or "")
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return False
    return any(entry == host and (allowed is None or allowed == port) for entry, allowed in entries)


def _address_of(urls: list[str], entries: list[tuple[str, int | None]]) -> str:
    """The one address: the one most connections use among those the list allowed; with none, the one host of the list
    with https; else none (the operator names it under Server › Verbindungen)."""
    kept = [url for url in urls if _on_list(url, entries)]
    if kept:
        counted = Counter(kept)
        return max(kept, key=lambda url: (counted[url], -kept.index(url)))
    if len(entries) == 1:
        host, port = entries[0]
        shown = f"[{host}]" if ":" in host else host
        return f"https://{shown}{f':{port}' if port is not None else ''}"
    return ""


def migrate(*, backup: bool = True) -> dict[str, int] | None:
    """The move from nexdiary's own Immich, once (``immich_moved``). Needs the master key (after ``vault.startup``).
    A backup goes first when there is anything to move. What it did, or None when it had run before."""
    from ..db import SessionLocal

    with SessionLocal() as db:
        values = settings_service.get_all(db)
        if values.get("immich_moved"):
            return None
        entries = _entries(values.get("immich_hosts"))
        rows = list(db.scalars(select(ImmichLink).order_by(ImmichLink.user_id)))
        if (entries or rows) and backup:
            from . import backups

            backups.create(kind=backups.UPDATE, note="before Immich as the shared module")
        urls: list[str] = []
        moved = unreadable = 0
        for row in rows:
            dek = vault.dek_for(row.user_id)
            try:
                data = json.loads(vault.open_text(dek, row.content_enc, _aad(row.user_id)))
            except (vault.SealError, ValueError):
                unreadable += 1
                continue
            if not isinstance(data, dict) or "address" in data or not data.get("url") or not data.get("key"):
                continue
            stamp = row.updated_at or utcnow()
            stamp = stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=UTC)
            url = str(data["url"])
            urls.append(url)
            converted = immich_link.Link(address=url, key=str(data["key"]), rights=[],
                                         email=str(data.get("email") or ""), version=str(data.get("version") or ""),
                                         since=stamp.astimezone(UTC).isoformat())
            row.content_enc = vault.seal_text(dek, json.dumps(converted.__dict__), _aad(row.user_id))
            if data.get("suggest") is False:
                account = db.get(Account, row.user_id)
                if account is not None:
                    account.profile = {**(account.profile if isinstance(account.profile, dict) else {}),
                                       "immich_suggest": False}
            moved += 1
        changes: dict[str, Any] = {"immich_moved": True}
        if not values.get("immich_address"):
            changes["immich_address"] = _address_of(urls, entries)
        settings_service.save(db, changes, commit=False)
        db.commit()
    if moved or unreadable or entries:
        logger.info("Immich moved to the shared module connections=%s unreadable=%s address=%s", moved, unreadable,
                    "set" if changes.get("immich_address") else "kept" if "immich_address" not in changes else "none")
    return {"moved": moved, "unreadable": unreadable}
