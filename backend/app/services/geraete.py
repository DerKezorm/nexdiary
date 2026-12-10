"""nexdiary's paired devices through the shared module geraete (``app/vendor/nexgeraete``, an addition to schema 18):
the app's ``AppConfig`` and the ``Store`` over its own tables ``app_devices``, ``app_pairings``, ``app_codes`` and
``app_gone_siblings``.

**A new app, no rows of before.** nexdiary never paired a device: there is no published app and no older form, so the
module's form ``nex`` is the only one (``form=FORM_NEX``), no kind is "legacy" (``legacy_kinds=()``). Keys begin with
``ndd_``; only their SHA-256 is kept.

**The dead frame ``auth_sessions.kind='device'``** of the shared account module stays unused: a device lives in
``app_devices``, the account module's lists reach it through ``konten_store`` (``device-<id>``).

**Two switches** of the operator under Server › Verbindungen (``schluessel``): ``app_enabled`` ("iPhone-App
erlauben") and ``app_pairing_allowed`` ("Neue Geräte verbinden"), both on from the start.

**Push.** Three kinds of nexdiary's own, all of them about the family side of the diary and none carrying what anybody
wrote: ``shared`` (a day was shared with you), ``family`` (somebody answered the family question), ``capsule`` (a time
capsule came or opened). ``tell`` sends them beside the push to browsers; the words name a person and a date, never a
title or a text of the diary.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any, ClassVar

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal
from ..models import OPERATOR, Account, AppCode, AppDevice, AppGoneSibling, AppPairing
from ..vendor import nexgeraete
from ..vendor.nexgeraete import (
    VIA_ICLOUD,
    ConnectCode,
    Device,
    DeviceChange,
    Holder,
    NewDevice,
    NewPairing,
    Pairing,
    PushKind,
    PushState,
)
from . import settings_service, totp

logger = logging.getLogger("nexdiary.devices")

#: The start of a device key.
KEY_PREFIX = "ndd_"
#: The operator's switches, under nexdiary's settings (the same names ``schluessel_store.SWITCHES`` gives them).
SETTINGS = {nexgeraete.SWITCH_APP: "app_enabled", nexgeraete.SWITCH_PAIRING: "app_pairing_allowed"}
#: Used pairings and codes are kept a day, then they go at the next new one.
KEEP_USED = timedelta(days=1)

SHARED = "shared"
FAMILY = "family"
CAPSULE = "capsule"

#: Somebody shared a day of their diary with you.
SHARED_KIND = PushKind(
    id=SHARED,
    title={"de": "Geteilte Tage", "en": "Shared days", "fr": "Jours partagés"},
    hint={"de": "Wenn dir jemand einen Tag aus dem Tagebuch zeigt.",
          "en": "When somebody shows you a day of their diary.",
          "fr": "Quand quelqu’un vous montre un jour de son journal."},
)
#: Somebody else answered today's family question.
FAMILY_KIND = PushKind(
    id=FAMILY,
    title={"de": "Familienfrage", "en": "Family question", "fr": "Question de famille"},
    hint={"de": "Wenn jemand aus der Familie die Frage des Tages beantwortet hat.",
          "en": "When somebody in the family answered the question of the day.",
          "fr": "Quand quelqu’un de la famille a répondu à la question du jour."},
)
#: A time capsule came for you, or one has opened.
CAPSULE_KIND = PushKind(
    id=CAPSULE,
    title={"de": "Zeitkapseln", "en": "Time capsules", "fr": "Capsules temporelles"},
    hint={"de": "Wenn eine Zeitkapsel für dich ankommt und wenn sie sich öffnet.",
          "en": "When a time capsule comes for you and when it opens.",
          "fr": "Quand une capsule temporelle arrive pour vous et quand elle s’ouvre."},
)

#: The words of the notifications, in the person's language. A name, a date, never what anybody wrote.
WORDS = {
    "de": {
        SHARED: ("Geteilter Tag", "{name} hat einen Tag mit dir geteilt: {date}."),
        FAMILY: ("Familienfrage", "{name} hat die Familienfrage beantwortet."),
        "capsule_arrived": ("Zeitkapsel", "{name} hat dir eine Zeitkapsel geschickt. Sie öffnet sich am {date}."),
        "capsule_opened": ("Zeitkapsel", "Eine Zeitkapsel von {name} hat sich geöffnet."),
        "capsule_opened_self": ("Zeitkapsel", "Dein Brief an dich selbst hat sich geöffnet."),
        "capsule_opened_gone": ("Zeitkapsel", "Eine Zeitkapsel von einem gelöschten Konto hat sich geöffnet."),
    },
    "en": {
        SHARED: ("Shared day", "{name} shared a day with you: {date}."),
        FAMILY: ("Family question", "{name} answered the family question."),
        "capsule_arrived": ("Time capsule", "{name} sent you a time capsule. It opens on {date}."),
        "capsule_opened": ("Time capsule", "A time capsule from {name} has opened."),
        "capsule_opened_self": ("Time capsule", "Your letter to yourself has opened."),
        "capsule_opened_gone": ("Time capsule", "A time capsule from a deleted account has opened."),
    },
    "fr": {
        SHARED: ("Jour partagé", "{name} a partagé un jour avec vous : {date}."),
        FAMILY: ("Question de famille", "{name} a répondu à la question de famille."),
        "capsule_arrived": ("Capsule temporelle",
                            "{name} vous a envoyé une capsule temporelle. Elle s’ouvrira le {date}."),
        "capsule_opened": ("Capsule temporelle", "Une capsule temporelle de {name} s’est ouverte."),
        "capsule_opened_self": ("Capsule temporelle", "Votre lettre à vous-même s’est ouverte."),
        "capsule_opened_gone": ("Capsule temporelle", "Une capsule temporelle d’un compte supprimé s’est ouverte."),
    },
}
MONTHS = {
    "de": ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November",
           "Dezember"),
    "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"),
    "fr": ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
           "décembre"),
}


class Hooks:
    """What the module's routes post to the relay with and what time they see. In production the relay itself and the
    clock; the contract tests put their recorder here and move the clock on (``tests/nexgeraete_adapter.py``)."""

    send: Callable[[str, dict[str, Any]], int] | None = None
    offset: timedelta = timedelta(0)
    #: Who else hears of every new device before the mail (the contract tests).
    listeners: ClassVar[list[Callable[[Holder, Device], None]]] = []


def send(url: str, body: dict[str, Any]) -> int:
    return (Hooks.send or nexgeraete.push.post)(url, body)


def clock() -> datetime:
    return datetime.now(UTC) + Hooks.offset


def relay_url() -> str:
    """The relay's address (``NEXDIARY_PUSH_RELAY``); empty: the operator wants nothing to go out."""
    return get_settings().push_relay.strip().rstrip("/")


def server_id() -> str:
    """A fixed mark of this server that every notification names, so that the app finds the account it belongs to: a
    keyed hash, nothing to learn from it."""
    secret = get_settings().resolved_secret_key().encode("utf-8")
    return hmac.new(secret, b"nexdiary-server-id", hashlib.sha256).hexdigest()[:16]


CONFIG = nexgeraete.AppConfig(
    app="nexdiary",
    scheme="nexdiary",
    token_prefix=KEY_PREFIX,
    form=nexgeraete.FORM_NEX,
    app_store_url="",
    relay_url=relay_url,
    push_info="nexdiary-push-v1",
    kinds=(SHARED_KIND, FAMILY_KIND, CAPSULE_KIND),
    legacy_kinds=(),
    server_id=server_id,
)


def _kinds(raw: Any) -> dict[str, bool]:
    return {str(key): bool(value) for key, value in raw.items()} if isinstance(raw, dict) else {}


def device_of(row: AppDevice) -> Device:
    push = None
    if row.push_ticket and row.push_key:
        understands = tuple(row.push_understands) if isinstance(row.push_understands, list) else None
        push = PushState(row.push_ticket, row.push_key, understands)
    return Device(
        id=row.id,
        account_id=row.account_id,
        name=row.name,
        kind=row.kind or "ios",
        model=row.model,
        system=row.system,
        app_version=row.app_version,
        via=row.via,
        created_at=row.created_at,
        last_seen_at=row.last_seen_at,
        push=push,
        kinds=_kinds(row.push_kinds),
    )


def describe(row: AppDevice) -> str:
    """The device in one line for the account module's lists: "Kims iPhone (iPhone 16 Pro)"."""
    return nexgeraete.describe(device_of(row))


def _pairing(row: AppPairing | None) -> Pairing | None:
    if row is None:
        return None
    return Pairing(id=row.id, account_id=row.account_id, secret_hash=row.secret_hash, code_hash=row.code_hash,
                   created_at=row.created_at, expires_at=row.expires_at, used_at=row.used_at, device_id=row.device_id)


class GeraeteStore:
    """The module's ``Store`` over nexdiary's tables and settings. One session, one transaction per request."""

    def __init__(self, db: Session) -> None:
        self.db = db

    # --- Devices ------------------------------------------------------------------------------------------------

    def _row(self, device_id: Any) -> AppDevice | None:
        return self.db.get(AppDevice, int(device_id)) if str(device_id).isdigit() else None

    def devices_of(self, account_id: Any) -> list[Device]:
        if not str(account_id).isdigit():
            return []
        rows = self.db.scalars(select(AppDevice).where(AppDevice.account_id == int(account_id))
                               .order_by(AppDevice.created_at.desc(), AppDevice.id.desc()))
        return [device_of(row) for row in rows]

    def device(self, device_id: Any) -> Device | None:
        row = self._row(device_id)
        return device_of(row) if row is not None else None

    def device_by_hash(self, token_hash: str) -> Device | None:
        row = self.db.scalar(select(AppDevice).where(AppDevice.key_hash == token_hash))
        return device_of(row) if row is not None else None

    def add_device(self, new: NewDevice) -> Device:
        row = AppDevice(account_id=int(new.account_id), name=new.name[: CONFIG.name_max], key_hash=new.token_hash,
                        created_at=new.created_at, kind=new.kind, model=new.model, system=new.system,
                        app_version=new.app_version, via=new.via)
        self.db.add(row)
        self.db.flush()
        return device_of(row)

    def change_device(self, device_id: Any, change: DeviceChange) -> Device:
        row = self._row(device_id)
        if row is None:
            raise nexgeraete.DeviceRefused("not_found")
        for name in ("name", "model", "system", "app_version"):
            value = getattr(change, name)
            if value is not None:
                setattr(row, name, value)
        self.db.flush()
        return device_of(row)

    def remove_device(self, device_id: Any) -> None:
        """A device that came in over iCloud leaves the moment it was made in ``app_gone_siblings`` (G33), for the
        limit of new devices per hour."""
        row = self._row(device_id)
        if row is None:
            return
        if row.via == VIA_ICLOUD and row.created_at is not None:
            self.db.execute(delete(AppGoneSibling).where(AppGoneSibling.created_at < clock() - timedelta(hours=1)))
            self.db.add(AppGoneSibling(account_id=row.account_id, created_at=row.created_at))
        self.db.execute(delete(AppDevice).where(AppDevice.id == row.id))
        self.db.flush()

    def sibling_times(self, account_id: Any, since: datetime) -> list[datetime]:
        """When each device of the account that came in over iCloud at or after ``since`` was made, the disconnected
        ones included (G33)."""
        if not str(account_id).isdigit():
            return []
        living = self.db.scalars(select(AppDevice.created_at).where(
            AppDevice.account_id == int(account_id), AppDevice.via == VIA_ICLOUD, AppDevice.created_at >= since))
        gone = self.db.scalars(select(AppGoneSibling.created_at).where(
            AppGoneSibling.account_id == int(account_id), AppGoneSibling.created_at >= since))
        return [*living, *gone]

    def touch(self, device_id: Any, when: datetime) -> None:
        if str(device_id).isdigit():
            self.db.execute(update(AppDevice).where(AppDevice.id == int(device_id)).values(last_seen_at=when))

    def idle_devices(self, before: datetime) -> list[Device]:
        rows = self.db.scalars(select(AppDevice).where(
            ((AppDevice.last_seen_at.is_not(None)) & (AppDevice.last_seen_at < before))
            | ((AppDevice.last_seen_at.is_(None)) & (AppDevice.created_at < before))
        ))
        return [device_of(row) for row in rows]

    def set_push(self, device_id: Any, state: PushState | None) -> None:
        row = self._row(device_id)
        if row is None:
            return
        row.push_ticket = state.ticket if state else None
        row.push_key = state.key if state else None
        row.push_understands = list(state.understands) if state and state.understands is not None else None
        self.db.flush()

    def set_kinds(self, device_id: Any, kinds: dict[str, bool]) -> None:
        row = self._row(device_id)
        if row is not None:
            row.push_kinds = dict(kinds)
            self.db.flush()

    # --- Accounts -----------------------------------------------------------------------------------------------

    def holder(self, account_id: Any) -> Holder | None:
        """``None`` only when the account is gone for good; blocked or deleted within its 30 days it is ``out``. A
        device has no session: it waits for a second factor the operator asks for (``totp.factor_missing``), as an
        API key does."""
        if not str(account_id).isdigit():
            return None
        row = self.db.get(Account, int(account_id))
        if row is None:
            return None
        language = row.language or row.browser_language or "en"
        return Holder(
            id=row.id,
            name=row.display_name or row.name,
            login=row.name,
            email=row.email or "",
            avatar="",
            operator=row.role == OPERATOR,
            out=row.out,
            language=language[:2].lower(),
            factor_owed=totp.factor_missing(self.db, row),
        )

    def operators(self) -> list[Any]:
        return list(self.db.scalars(select(Account.id).where(
            Account.role == OPERATOR, Account.blocked_at.is_(None), Account.deleted_at.is_(None))))

    # --- Pairings and one-time codes ----------------------------------------------------------------------------

    def add_pairing(self, new: NewPairing) -> Pairing:
        row = AppPairing(id=new.id, account_id=int(new.account_id), secret_hash=new.secret_hash,
                         code_hash=new.code_hash, created_at=new.created_at, expires_at=new.expires_at)
        self.db.add(row)
        self.db.flush()
        return _pairing(row)  # type: ignore[return-value]

    def pairing(self, pairing_id: str) -> Pairing | None:
        return _pairing(self.db.get(AppPairing, pairing_id[:32]))

    def pairing_by_code(self, code_hash: str) -> Pairing | None:
        return _pairing(self.db.scalars(select(AppPairing).where(AppPairing.code_hash == code_hash)
                                        .order_by(AppPairing.created_at.desc())).first())

    def open_pairings(self, account_id: Any, now: datetime) -> list[Pairing]:
        rows = self.db.scalars(select(AppPairing).where(
            AppPairing.account_id == int(account_id), AppPairing.used_at.is_(None), AppPairing.expires_at > now))
        return [found for row in rows if (found := _pairing(row)) is not None]

    def use_pairing(self, pairing_id: str, device_id: Any, when: datetime) -> bool:
        """One conditional UPDATE: of two pickups at the same moment exactly one hits."""
        hit = self.db.execute(
            update(AppPairing)
            .where(AppPairing.id == pairing_id, AppPairing.used_at.is_(None), AppPairing.expires_at > when)
            .values(used_at=when, device_id=int(device_id) if device_id is not None else None)
        ).rowcount  # type: ignore[attr-defined]
        return bool(hit)

    def remove_pairing(self, pairing_id: str) -> None:
        self.db.execute(delete(AppPairing).where(AppPairing.id == pairing_id))

    def add_connect_code(self, new: ConnectCode) -> None:
        # Old pairings and codes go once a day has passed; nobody can use them any more.
        self.db.execute(delete(AppCode).where(AppCode.expires_at < new.created_at - KEEP_USED))
        self.db.execute(delete(AppPairing).where(AppPairing.expires_at < new.created_at - KEEP_USED))
        self.db.add(AppCode(code_hash=new.code_hash, account_id=int(new.account_id), state=new.state,
                            challenge=new.challenge, created_at=new.created_at, expires_at=new.expires_at))
        self.db.flush()

    def take_connect_code(self, code_hash: str, when: datetime) -> ConnectCode | None:
        hit = self.db.execute(
            update(AppCode)
            .where(AppCode.code_hash == code_hash, AppCode.used_at.is_(None), AppCode.expires_at > when)
            .values(used_at=when)
        ).rowcount  # type: ignore[attr-defined]
        if not hit:
            return None
        row = self.db.get(AppCode, code_hash)
        if row is None:
            return None
        return ConnectCode(code_hash=row.code_hash, account_id=row.account_id, state=row.state,
                           challenge=row.challenge, created_at=row.created_at, expires_at=row.expires_at)

    # --- Switches and the transaction ---------------------------------------------------------------------------

    def switch(self, name: str) -> bool:
        setting = SETTINGS.get(name)
        return bool(settings_service.get(self.db, setting)) if setting else False

    def commit(self) -> None:
        self.db.commit()

    def rollback(self) -> None:
        self.db.rollback()


def store() -> Iterator[GeraeteStore]:
    """The dependency of the module's routes: one session per request."""
    with SessionLocal() as db:
        yield GeraeteStore(db)


def disconnect_all(db: Session, account_id: int) -> int:
    """Every paired device of the account goes ("sign out everywhere else", a password set by the operator)."""
    return nexgeraete.devices.disconnect_all(GeraeteStore(db), CONFIG, account_id)


def sweep() -> int:
    """The daily run (G27): devices unused for 365 days are disconnected."""
    with SessionLocal() as db:
        gone = nexgeraete.devices.sweep(GeraeteStore(db), CONFIG, clock())
    if gone:
        logger.info("Devices unused for a year disconnected count=%s", gone)
    return gone


def update_wanted() -> bool:
    """``updates.devices_want`` (G56, U24): whether a device of an operator understands and wants "a new version is
    out". Only then, and only with the update check allowed, does the background look at most once a day."""
    with SessionLocal() as db:
        return nexgeraete.notices.update_wanted(GeraeteStore(db), CONFIG)


def newer(version: str, current: str, url: str) -> int:
    """``updates.on_devices``: operators whose app understands it hear "nexdiary <version> is out" on their devices,
    once per version (G56). Gives how many devices took it."""
    with SessionLocal() as db:
        told = nexgeraete.notices.newer(GeraeteStore(db), CONFIG, version, current, url, send=send)
    return told.sent


def on_paired(holder: Holder, device: Device) -> None:
    """After a new device (G29, G50): the mail "Neue Anmeldung", as after a sign-in from a new browser, to a confirmed
    address and unless the person switched these notices off (``profile.notify_login``); the device's name and model
    in place of the browser (``nexgeraete.notices.letter``). Sent in the background: a slow mail server never holds
    the pairing up."""
    for listener in list(Hooks.listeners):
        listener(holder, device)
    from . import notices

    notices.later(_mail_paired, int(holder.id), device)


def _mail_paired(account_id: int, device: Device) -> None:
    from ..vendor import nexpost
    from . import diary, kontenpost

    with SessionLocal() as db:
        row = db.get(Account, account_id)
        if row is None or row.out:
            return
        profile = row.profile if isinstance(row.profile, dict) else {}
        if profile.get("notify_login") is False or not kontenpost.configured(db):
            return
        mail = kontenpost.new_sign_in(db, row)
        if mail is None:
            return
        public = settings_service.public_url(db)
        try:
            letter = nexgeraete.notices.letter(
                nexpost.letters, mail, device, language=kontenpost.language_for(db, row),
                link=f"{public}{kontenpost.SECURITY_PAGE}" if public else "", time_zone=diary.zone_of(row))
        except (nexpost.MailError, ValueError) as exc:
            logger.warning("Mail about a new device not sent reason=%s", type(exc).__name__)
            return
        try:
            kontenpost.deliver(db, letter)
        except kontenpost.MailError:
            kontenpost.queue(db, letter)
            logger.info("Mail about a new device waits in the outbox")
            return
        logger.info("Mail about a new device sent name=%s", row.name)


# --- nexdiary's own notifications ----------------------------------------------------------------------------------


def language_of(code: str) -> str:
    base = (code or "").split("-")[0].lower()
    return base if base in ("de", "fr") else "en"


def date_words(day: str, language: str) -> str:
    """``2026-12-03`` as "3. Dezember 2026", "3 December 2026" or "3 décembre 2026" ("1er" for the first)."""
    moment = date.fromisoformat(day)
    month = MONTHS[language][moment.month - 1]
    if language == "de":
        return f"{moment.day}. {month} {moment.year}"
    first = "1er" if language == "fr" and moment.day == 1 else str(moment.day)
    return f"{first} {month} {moment.year}"


def message(account: Account, kind: str, words: str, *, name: str = "", day: str = "", **fields: Any) -> dict[str, Any]:
    """The notification for ``account`` in its language: ``words`` names the line in ``WORDS`` (``shared``,
    ``family``, ``capsule_arrived`` …), ``name`` the other person, ``day`` a date the line speaks of."""
    language = language_of(account.language or account.browser_language)
    title, text = WORDS[language][words]
    filled = text.format(name=name, date=date_words(day, language) if day else "")
    return nexgeraete.push.message(kind, title, filled, **fields)


def tell(account_id: int, kind: str, words: str, *, name: str = "", day: str = "", collapse: str = "",
         **fields: Any) -> int:
    """One of nexdiary's notifications to the account's paired devices, beside the push to its browsers: only devices
    that understand ``kind`` and have it on, never to a blocked or deleted account, nothing while the operator's
    switch ``app`` is off or no relay is set. Gives how many devices took it; a failure is logged and touches
    nothing."""
    try:
        with SessionLocal() as db:
            account = db.get(Account, account_id)
            if account is None or account.out:
                return 0
            body = message(account, kind, words, name=name, day=day, **fields)
            told = nexgeraete.push.tell(GeraeteStore(db), CONFIG, account_id, kind, body, collapse=collapse,
                                        send=send)
    except Exception:
        logger.exception("A notification to the paired devices failed")
        return 0
    if told.sent:
        logger.info("Notification to paired devices kind=%s devices=%s", kind, told.sent)
    return told.sent


def name_of(account: Account) -> str:
    return account.display_name or account.name


def tell_shared(owner_id: int, day: str, to: list[int]) -> int:
    """"Kim hat einen Tag mit dir geteilt: 3. Dezember 2026." to each person a day was newly shared with, with what
    opens it (``owner``, ``date``, ``day``: the id of the module teilen); never its title. Gives how many devices took
    it."""
    with SessionLocal() as db:
        owner = db.get(Account, owner_id)
        if owner is None or owner.out:
            return 0
        name = name_of(owner)
    from .teilen_store import day_id

    return sum(tell(person, SHARED, SHARED, name=name, day=day, owner=owner_id, date=day,
                    day_id=day_id(owner_id, day), collapse=f"shared-{owner_id}-{day}")
               for person in to if person != owner_id)


def tell_shared_later(owner_id: int, day: str, to: list[int]) -> None:
    """``tell_shared`` in the background, once the share stands: a slow relay never holds the dialog up."""
    if not to:
        return
    from . import notices

    notices.later(tell_shared, owner_id, day, list(to))


def tell_family(account_id: int, day: str) -> int:
    """"Kim hat die Familienfrage beantwortet." to everybody else who takes part in the family question, with the date
    of the question; never the answer (the others read it only after answering themselves)."""
    from . import family

    with SessionLocal() as db:
        account = db.get(Account, account_id)
        if account is None or account.out:
            return 0
        name = name_of(account)
        rows = db.execute(select(Account.id, Account.profile).where(Account.in_use(), Account.id != account_id)).all()
        others = [row.id for row in rows if family.taking_part(row.profile)]
    return sum(tell(person, FAMILY, FAMILY, name=name, date=day, collapse=f"family-{day}") for person in others)


def tell_family_later(account_id: int, day: str) -> None:
    from . import notices

    notices.later(tell_family, account_id, day)


__all__ = [
    "CAPSULE",
    "CONFIG",
    "FAMILY",
    "KEY_PREFIX",
    "SETTINGS",
    "SHARED",
    "GeraeteStore",
    "Hooks",
    "clock",
    "describe",
    "device_of",
    "disconnect_all",
    "message",
    "newer",
    "on_paired",
    "send",
    "store",
    "sweep",
    "tell",
    "tell_family",
    "tell_family_later",
    "tell_shared",
    "tell_shared_later",
    "update_wanted",
]
