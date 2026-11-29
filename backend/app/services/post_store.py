"""nexdiary's side of the shared post module ``vendor/nexpost``: the ``Store`` over the operator's settings
(``smtp_*`` as 0.12.0 kept them, the password sealed as before) and the table ``mail_outbox``, and the worker that
sends what waits.

Every system mail goes through the module (post 1.1.0): the mails about an account (``services/kontenpost.py``) at
once, in the background where nobody waits for it, nexdiary's own letters (the notice of a removed provider link,
``services/notices.py``) through the outbox in the account's language. A mail the server does not take waits in the
outbox and is tried again after 1, 5, 15, 60 and 180 minutes, then given up; a letter put in the outbox is sent right
after the commit (``run_due`` as the module's ``outbox_runner``), and the minute loop in ``main`` takes what is left.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, event, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import MailOutbox, utcnow
from ..security import decrypt_secret, encrypt_secret
from ..vendor import nexpost
from ..vendor.nexpost import Letter, MailSettings, MailStatus, OutboxItem
from ..vendor.nexpost.model import Recipient
from . import settings_service

logger = logging.getLogger("nexdiary.mail")

#: Mails that went out or were given up stay this long for the operator's page, then go.
KEEP_DAYS = 14


#: The logo in every system mail (``cid:logo``): the quill of nexdiary.
LOGO = Path(__file__).resolve().parents[1] / "assets" / "mail-logo.png"


def _logo() -> bytes | None:
    return LOGO.read_bytes() if LOGO.is_file() else None


def configure() -> None:
    from ..config import get_settings

    # Without the background (the tests) a letter waits for the next round instead of a thread of its own.
    runner = None if get_settings().disable_background else (lambda: run_due())
    nexpost.configure(nexpost.AppConfig(app_name="nexdiary", display_name="nexdiary", logo=_logo(),
                                        logger_name="nexdiary.mail", outbox_runner=runner))


configure()


def _aware(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _moment(text: object) -> datetime | None:
    try:
        return _aware(datetime.fromisoformat(str(text))) if text else None
    except ValueError:
        return None


class PostStore:
    """``nexpost.Store`` over ``settings`` and ``mail_outbox``, inside one session."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._pending: list[Callable[[], None]] = []
        self._listening = False

    def mail_settings(self) -> MailSettings:
        values = settings_service.get_all(self.db)
        return MailSettings(
            host=str(values["smtp_host"] or ""),
            port=int(values["smtp_port"] or 587),
            security=nexpost.settings.security_of(str(values["smtp_security"] or "starttls")),
            user=str(values["smtp_user"] or ""),
            password=decrypt_secret(str(values["smtp_password_enc"] or "")),
            sender=str(values["smtp_from"] or ""),
            sender_name=str(values.get("smtp_sender_name") or ""),
        )

    def save_mail_settings(self, settings: MailSettings, password: str | None) -> None:
        changes: dict[str, object] = {
            "smtp_host": settings.host,
            "smtp_port": settings.port,
            "smtp_security": settings.security,
            "smtp_user": settings.user,
            "smtp_from": settings.sender,
            "smtp_sender_name": settings.sender_name,
        }
        if password is not None:
            changes["smtp_password_enc"] = encrypt_secret(password) if password else ""
        settings_service.save(self.db, changes, commit=False)

    def _keyed(self, key: str) -> int | None:
        return self.db.scalar(select(MailOutbox.id).where(MailOutbox.key == key))

    def add_to_outbox(self, letter: Letter, now: datetime) -> int:
        """The whole letter (headers and key with it, post 1.1.0); a key the outbox holds already is taken once."""
        if letter.key:
            held = self._keyed(letter.key)
            if held is not None:
                return held
        row = MailOutbox(letter=json.dumps(nexpost.model.letter_data(letter)), created_at=now, next_at=now,
                         key=letter.key or None)
        try:
            # Two requests with the same key at once: the unique index lets one in, the other takes its row.
            with self.db.begin_nested():
                self.db.add(row)
                self.db.flush()
        except IntegrityError:
            held = self._keyed(letter.key)
            if held is None:
                raise
            return held
        return row.id

    @staticmethod
    def _item(row: MailOutbox) -> OutboxItem:
        return OutboxItem(
            id=row.id,
            # The JSON of before (``Letter.__dict__`` of post 1.0.0) reads too.
            letter=nexpost.model.letter_from(json.loads(row.letter)),
            created_at=_aware(row.created_at) or utcnow(),
            next_at=_aware(row.next_at) or utcnow(),
            attempts=row.attempts,
            error=row.error,
        )

    def due(self, now: datetime, limit: int) -> list[OutboxItem]:
        rows = self.db.scalars(
            select(MailOutbox)
            .where(MailOutbox.sent_at.is_(None), MailOutbox.next_at.is_not(None), MailOutbox.next_at <= now)
            .order_by(MailOutbox.created_at, MailOutbox.id)
            .limit(limit)
        )
        return [self._item(row) for row in rows]

    def claim(self, item_id: int | str, now: datetime, until: datetime) -> bool:
        result = self.db.execute(
            update(MailOutbox)
            .where(MailOutbox.id == int(item_id), MailOutbox.sent_at.is_(None), MailOutbox.next_at.is_not(None),
                   MailOutbox.next_at <= now)
            .values(next_at=until)
        )
        return int(result.rowcount or 0) == 1

    def mark_sent(self, item_id: int | str) -> None:
        self.db.execute(update(MailOutbox).where(MailOutbox.id == int(item_id)).values(sent_at=utcnow(), next_at=None))

    def mark_failed(self, item_id: int | str, attempts: int, next_at: datetime | None, error: str) -> None:
        self.db.execute(
            update(MailOutbox).where(MailOutbox.id == int(item_id))
            .values(attempts=attempts, next_at=next_at, error=error[:500])
        )

    def note_result(self, status: MailStatus) -> None:
        settings_service.save(self.db, {
            "mail_last_ok_at": status.last_ok_at.isoformat() if status.last_ok_at else "",
            "mail_last_error": status.last_error or "",
            "mail_last_error_at": status.last_error_at.isoformat() if status.last_error_at else "",
        }, commit=False)

    def mail_status(self) -> MailStatus:
        values = settings_service.get_all(self.db)
        return MailStatus(
            last_ok_at=_moment(values.get("mail_last_ok_at")),
            last_error=str(values.get("mail_last_error") or ""),
            last_error_at=_moment(values.get("mail_last_error_at")),
        )

    # --- post 1.1.0 ---------------------------------------------------------------------------------------------
    def waiting(self) -> int:
        return int(self.db.scalar(select(func.count()).select_from(MailOutbox).where(
            MailOutbox.sent_at.is_(None), MailOutbox.next_at.is_not(None))) or 0)

    def on_commit(self, callback: Callable[[], None]) -> None:
        """Once, after this transaction's commit; a rollback drops it (the module's nudge of the outbox)."""
        if not self._listening:
            event.listen(self.db, "after_commit", self._committed)
            event.listen(self.db, "after_soft_rollback", self._rolled_back)
            self._listening = True
        self._pending.append(callback)

    def _committed(self, session: Session) -> None:
        pending, self._pending = self._pending, []
        for callback in pending:
            callback()

    def _rolled_back(self, session: Session, previous: Any) -> None:
        if not getattr(previous, "nested", False):  # a savepoint's rollback leaves the transaction alive
            self._pending = []

    def recipient(self, account: object) -> Recipient | None:
        """Where nexdiary writes to an account: its address when it counts, in the language of every mail to it
        (konten 1.2.0, ``kontenpost.language_for``: its own, its browser's, the operator's), with its name and time
        zone."""
        from ..models import Account
        from . import diary, kontenpost

        row = self.db.get(Account, int(account)) if str(account).isdigit() else None  # type: ignore[call-overload]
        if row is None or row.deleted_at is not None or not row.email or not row.email_confirmed:
            # A deleted account gets no mail in its 30 days (plan "Einstellungen").
            return None
        zone = diary.zone_of(row)
        return Recipient(row.email, kontenpost.language_for(self.db, row), row.display_name or row.name,
                         getattr(zone, "key", "") or "")

    def commit(self) -> None:
        self.db.commit()

    def rollback(self) -> None:
        self.db.rollback()


@contextmanager
def own_store() -> Iterator[PostStore]:
    from ..db import SessionLocal

    with SessionLocal() as db:
        yield PostStore(db)


def run_due() -> int:
    """What the minute loop calls: send what is due, and forget what went out or was given up long ago."""
    with own_store() as store:
        sent = nexpost.outbox.run_once(store)
        limit = utcnow() - timedelta(days=KEEP_DAYS)
        store.db.execute(delete(MailOutbox).where(MailOutbox.created_at < limit, MailOutbox.next_at.is_(None)))
        store.commit()
    return sent
