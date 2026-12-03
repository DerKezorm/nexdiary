"""The shared module teilen (``vendor/nexteilen``, since 0.14.0) over nexdiary's own tables: a day of a person is the
thing, ``shares`` holds who sees it and with what, the accounts are the people.

- **The thing** is one page of one person's diary, ``kind`` ``day``, its id ``<owner>-<date>`` (``3-2026-10-05``):
  the owner is part of the id, so that whoever a day is shared with names the very same day (to leave it). A date
  without a page is no thing; a blocked or deleted owner's days are none either (nobody reads them).
- **One level, ``read``,** and two switches of a share (``Option``, teilen 0.1.2): ``with_values`` (the ratings of the
  day) and ``with_notes`` (the raw notes and their photos), both off for a new share, as the dialog of before had them.
  Only the owner shares; nobody passes a day on.
- **Nothing sealed leaves the owner's key.** A share is a row with two switches; whoever reads a shared day gets the
  owner's page opened at that moment with the owner's key, only the parts the share allows (``services/sharing.py``,
  unchanged). The module only sees the date: the name of the thing is the date in words, never the title (which is
  sealed). The mail "… shared … with you" names the same date, so neither a mail nor the outbox in the database holds
  anything of the page.
- **No guest link** (decision 7: never for a diary). The store still answers the module's questions about one.
- **Mail** "X shared the diary page of 5 October 2026 with you" over ``post`` when a day is newly shared with somebody
  who has a confirmed address; nothing on a changed switch, a share taken back or a person leaving. On until the
  person switches it off (teilen 0.1.3, decision 8): ``profile["share_mail"]``, beside the reminder and the mail at a
  new sign-in, read by ``share_mail``.

Writing a share is one statement that checks what the old route checked in the same breath (the person is another
active account, the page stands): a block, a deletion or a page deleted in between cannot slip through.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, tzinfo
from typing import Any
from urllib.parse import quote

from fastapi import Request
from sqlalchemy import bindparam, delete, func, select, text
from sqlalchemy.orm import Session

from ..models import OPERATOR, Account, Share, UtcDateTime
from ..security import decrypt_secret, encrypt_secret
from ..vendor import nexpost, nexteilen
from . import diary, geraete, notices, settings_service
from .post_store import PostStore

KIND = "day"
LEVELS = (nexteilen.READ,)
VALUES = "with_values"
NOTES = "with_notes"
OPTIONS = (
    nexteilen.Option(VALUES, {"de": "Werte", "en": "Values"}),
    nexteilen.Option(NOTES, {"de": "Notizen", "en": "Notes"}),
)
#: Where the browser opens a day shared with somebody.
LINK = "/geteilt/{owner}/{date}"
#: The context of a sealed token (no day has a guest link; the store still answers the module).
TOKEN_CONTEXT = "nexdiary-share-link"


def day_id(owner: int, day: str) -> str:
    """The id of a day as the module and the page name it: ``<owner>-<date>``."""
    return f"{owner}-{day}"


def parse_day_id(text: str) -> tuple[int, str]:
    """Owner and date of a day's id; ``ValueError`` for anything that cannot be one (the module answers 404)."""
    if not isinstance(text, str) or not text.isascii() or len(text) > 24:
        raise ValueError(text)
    owner, _, day = text.partition("-")
    if not owner.isdigit() or owner != str(int(owner)) or not diary.DATE_PATTERN.match(day):
        raise ValueError(text)
    date.fromisoformat(day)
    return int(owner), day


def _canonical(text: str) -> str:
    owner, day = parse_day_id(text)
    return day_id(owner, day)


def date_words(day: str, language: str) -> str:
    """The date as a person reads it: "5. Oktober 2026", "5 October 2026" (German or English, like the pushes)."""
    moment = date.fromisoformat(day)
    lang = notices.language_of(language)
    month = notices.MONTHS[lang][moment.month - 1]
    return f"{moment.day}. {month} {moment.year}" if lang == "de" else f"{moment.day} {month} {moment.year}"


def configure() -> None:
    nexteilen.configure(nexteilen.AppConfig(
        app_name="nexdiary",
        kinds=(nexteilen.Kind(
            KIND,
            levels=LEVELS,
            guest=False,
            phrase={"de": "die Tagebuchseite vom {name}", "en": "the diary page of {name}",
                    "fr": "la page de journal du {name}"},
            thing_id=_canonical,
            options=OPTIONS,
        ),),
    ))


class TeilenStore:
    """``nexteilen.Store`` inside one session. ``language`` the language of the one who asks (the date in the name of
    the thing), ``base`` the server's address for the button of the mail."""

    def __init__(self, db: Session, *, base: str = "", language: str = "") -> None:
        self.db = db
        self.base = base
        self.language = language
        self._post: PostStore | None = None
        # New shares of this request, told to the paired devices of their people once they stand (``commit``).
        self._told: list[tuple[int, str, int]] = []

    # --- Things and shares --------------------------------------------------------------------------------------

    def _owner_active(self, owner: int) -> bool:
        row = self.db.get(Account, owner)
        return row is not None and not row.out

    def thing(self, kind: str, thing_id: Any) -> nexteilen.Thing | None:
        if kind != KIND:
            return None
        try:
            owner, day = parse_day_id(str(thing_id))
        except ValueError:
            return None
        if not self._owner_active(owner) or not diary.day_exists(self.db, owner, day):
            return None
        return nexteilen.Thing(kind=KIND, id=day_id(owner, day), name=date_words(day, self.language), owner=owner,
                               levels=LEVELS, guest=False, link=LINK.format(owner=owner, date=day))

    def shares(self, kind: str, thing_id: Any) -> list[nexteilen.Share]:
        if kind != KIND:
            return []
        try:
            owner, day = parse_day_id(str(thing_id))
        except ValueError:
            return []
        # A page that goes takes its shares (``ON DELETE CASCADE``): a day has no trash.
        rows = self.db.execute(
            select(Share.to_user_id, Share.with_values, Share.with_notes, Share.created_at)
            .join(Account, Account.id == Share.to_user_id)
            .where(Share.owner_id == owner, Share.day_date == day, Account.deleted_at.is_(None))
            .order_by(Share.created_at, Share.id)
        ).all()
        return [nexteilen.Share(account=row.to_user_id, level=nexteilen.READ, since=row.created_at,
                                options={VALUES: bool(row.with_values), NOTES: bool(row.with_notes)}) for row in rows]

    def set_share(self, kind: str, thing_id: Any, account: Any, level: str, change: nexteilen.Change) -> None:
        owner, day = parse_day_id(str(thing_id))
        options = dict(change.options)
        # The person must be another account that is neither blocked nor deleted, and the page must stand: checked in
        # the statement that writes (as ``sharing.share_day`` does), so a block or a deletion in between cannot slip
        # through.
        written = self.db.execute(
            text(
                "INSERT INTO shares (owner_id, day_date, to_user_id, with_values, with_notes, created_at) "
                "SELECT :owner, :day, users.id, :values, :notes, :now FROM users "
                "WHERE users.id = :to AND users.id != :owner "
                "AND users.blocked_at IS NULL AND users.deleted_at IS NULL "
                "AND EXISTS (SELECT 1 FROM days WHERE days.user_id = :owner AND days.date = :day) "
                "ON CONFLICT (owner_id, day_date, to_user_id) DO UPDATE SET "
                "with_values = excluded.with_values, with_notes = excluded.with_notes"
            ).bindparams(bindparam("now", type_=UtcDateTime())),
            {"owner": owner, "day": day, "to": int(account), "values": bool(options.get(VALUES, False)),
             "notes": bool(options.get(NOTES, False)), "now": diary.now()},
        )
        if written.rowcount != 1:  # type: ignore[attr-defined]
            if not diary.day_exists(self.db, owner, day):
                raise nexteilen.ShareError("share_not_found", "Not found.")
            raise nexteilen.ShareError("share_person_not_found", "This person does not exist.")
        if change.before is None:
            self._told.append((owner, day, int(account)))

    def remove_share(self, kind: str, thing_id: Any, account: Any, change: nexteilen.Change) -> None:
        owner, day = parse_day_id(str(thing_id))
        self.db.execute(delete(Share).where(Share.owner_id == owner, Share.day_date == day,
                                            Share.to_user_id == int(account)))

    # --- People -----------------------------------------------------------------------------------------------

    @staticmethod
    def _person(row: Any) -> nexteilen.Person:
        gone = row.deleted_at is not None or row.blocked_at is not None
        picture = ""
        if row.avatar_at is not None and not gone:
            # The address the page has always used (``avatarUrl``): the time it was set makes a new picture a new one.
            picture = f"/api/avatars/{row.id}?v={quote(row.avatar_at.isoformat(), safe='')}"
        return nexteilen.Person(id=row.id, name=row.display_name or row.name, picture=picture, blocked=gone)

    _COLUMNS = (Account.id, Account.name, Account.display_name, Account.avatar_at, Account.blocked_at,
                Account.deleted_at)

    def people(self) -> list[nexteilen.Person]:
        rows = self.db.execute(select(*self._COLUMNS).where(Account.deleted_at.is_(None)).order_by(Account.id)).all()
        return [self._person(row) for row in rows]

    def person(self, account: Any) -> nexteilen.Person | None:
        if not str(account).isdigit():
            return None
        row = self.db.execute(select(*self._COLUMNS).where(Account.id == int(account))).first()
        return self._person(row) if row is not None else None

    def person_by_address(self, address: str) -> nexteilen.Person | None:
        rows = self.db.execute(select(*self._COLUMNS).where(func.lower(Account.email) == address.strip().lower(),
                                                            Account.email != "", Account.deleted_at.is_(None))).all()
        return self._person(rows[0]) if len(rows) == 1 else None

    # --- Guest links: never for a diary (decision 7) -------------------------------------------------------------

    def guest_link(self, kind: str, thing_id: Any) -> nexteilen.GuestLink | None:
        return None

    def save_guest_link(self, kind: str, thing_id: Any, link: nexteilen.GuestLink) -> None:
        raise RuntimeError("a diary has no guest link")

    def remove_guest_link(self, kind: str, thing_id: Any) -> None:
        return None

    def guest_link_by_hash(self, token_hash: str) -> tuple[str, Any, nexteilen.GuestLink] | None:
        return None

    def guest_links_allowed(self) -> bool:
        return False

    def seal(self, text: str) -> str:
        return encrypt_secret(text, TOKEN_CONTEXT)

    def unseal(self, sealed: str) -> str:
        return decrypt_secret(sealed, TOKEN_CONTEXT)

    def time_zone(self, account: Any) -> tzinfo:
        row = self.db.get(Account, int(account))
        return diary.zone_of(row) if row is not None else diary.zone_of(Account())

    def base_url(self) -> str:
        return self.base

    # --- Mail ---------------------------------------------------------------------------------------------------

    def share_mail(self, account: Any) -> bool:
        """The person's choice of the mail "X shared a day with you" (teilen 0.1.3, decision 8), kept with the other
        notification choices in ``Account.profile["share_mail"]`` (My account › Notifications): on unless switched
        off, only a stored ``false`` counts as off."""
        row = self.db.get(Account, int(account)) if str(account).isdigit() else None
        profile = row.profile if row is not None else None
        return not (isinstance(profile, dict) and profile.get("share_mail") is False)

    def notify(self, account: Any) -> Any:
        # Its confirmed address in its language (else the first operator's), as every letter of nexdiary.
        self._post = self._post or PostStore(self.db)
        return self._post.recipient(account)

    def send(self, letter: Any) -> None:
        self._post = self._post or PostStore(self.db)
        nexpost.outbox.queue(self._post, letter)

    def commit(self) -> None:
        self.db.commit()
        told, self._told = self._told, []
        for owner, day, person in told:
            geraete.tell_shared_later(owner, day, [person])


def request_store(request: Request) -> Iterator[TeilenStore]:
    """The dependency of the module's routes: a store over a session of its own, in the language of the page that asks
    (the date in the dialog's title), with the server's address (the public one the operator set, else as the request
    reached it) for the button of the mail."""
    from ..db import SessionLocal
    from ..routers.auth import interface_language

    with SessionLocal() as db:
        base = settings_service.public_url(db) or str(request.base_url).rstrip("/")
        yield TeilenStore(db, base=base, language=interface_language(request))


def viewer_of(account: Account) -> nexteilen.Viewer:
    return nexteilen.Viewer(id=account.id, operator=account.role == OPERATOR, language=account.language or "")
