"""The mails of the shared account module, through the shared post module: the account module says what to send
(``nexkonten.Mail``), this builds the link from the public address and the token, writes the letter
(``nexpost.letters``) in the language of the account, else the first operator's, else English, and sends it through
``mailer.send_letter`` (``mailer._send``, the one place that speaks SMTP).

- ``send_now``: at once (a link somebody waits for: a new address, a forgotten password, the operator's link, an
  invitation). A server that does not take it leaves the letter in the outbox for another try
  (``services/post_store.py``), unless the caller wants to hear it failed (``keep=False``).
- ``send_later``: the same in the background (``notices.later``): a notice (a new username, a changed address, a reset
  second factor) never holds a request up, nor tells by its time whether there was anything to send.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import OPERATOR, Account
from ..vendor import nexkonten, nexpost
from . import mailer, settings_service
from .post_store import PostStore

logger = logging.getLogger("nexdiary.mail")

#: Where each link leads in the interface.
PAGES = {
    nexkonten.MAIL_RESET: "/reset/",
    nexkonten.MAIL_CONFIRM_EMAIL: "/email/",
}


def link_for(db: Session, mail: nexkonten.Mail, base: str = "") -> str:
    page = PAGES.get(mail.kind)
    if not page or not mail.token:
        return ""
    return f"{base or settings_service.public_url(db)}{page}{mail.token}"


def can_mail(db: Session) -> bool:
    """A mail server and the public address (a link in a mail never points anywhere a request made up)."""
    return mailer.configured(db) and bool(settings_service.public_url(db))


def language_for(db: Session, account: Account | None) -> str:
    """The language of a mail to ``account``: its own, else the first operator's, else English (the post module has
    German, English and French)."""
    choices: list[str] = []
    if account is not None:
        choices.append(account.language)
    first = db.scalar(select(Account).where(Account.role == OPERATOR).order_by(Account.id).limit(1))
    if first is not None:
        choices.append(first.language)
    for choice in choices:
        short = (choice or "").strip().lower()[:2]
        if short in nexpost.letters.LANGUAGES:
            return short
    return "en"


#: The page the mail "New sign-in" leads to: Security, with the list of signed-in devices.
SECURITY_PAGE = "/settings/security"


def letter_of(db: Session, mail: nexkonten.Mail, *, by: str = "", where: str = "", days: int = 0,
              base: str = "") -> nexpost.Letter:
    """The letter of a mail of the account module; ``ValueError``/``MailError`` for an address it refuses. A new
    sign-in names the browser on its system and the moment in the person's time zone, and leads to Security (with the
    public address only: never one a request named); never where the sign-in came from."""
    from . import diary

    account = db.get(Account, int(mail.account_id)) if str(mail.account_id).isdigit() else None
    if mail.kind == nexkonten.MAIL_NEW_SIGN_IN:
        public = base or settings_service.public_url(db)
        return nexpost.letters.from_account_mail(
            mail, language=language_for(db, account), link=f"{public}{SECURITY_PAGE}" if public else "",
            where=where, time_zone=diary.zone_of(account) if account is not None else None)
    return nexpost.letters.from_account_mail(mail, language=language_for(db, account),
                                             link=link_for(db, mail, base), by=by, where=where, days=days)


def new_sign_in(db: Session, account: Account) -> nexkonten.Mail | None:
    """The mail "New sign-in" of the account module for an address that counts (``sessions.new_sign_in``, with the
    moment), None without one."""
    from .konten_store import KontenStore

    konto = KontenStore(db).get_account(account.id)
    return nexkonten.sessions.new_sign_in(konto, known=False) if konto is not None else None


def _deleted(db: Session, account_id: object) -> bool:
    """A deleted account gets no mail in its 30 days (plan "Einstellungen")."""
    account = db.get(Account, int(account_id)) if str(account_id).isdigit() else None  # type: ignore[call-overload]
    return account is not None and account.deleted_at is not None


def queue(db: Session, letter: nexpost.Letter) -> None:
    nexpost.outbox.queue(PostStore(db), letter)
    db.commit()


def send_now(db: Session, mail: nexkonten.Mail | None, *, by: str = "", where: str = "", days: int = 0,
             keep: bool = True, base: str = "") -> bool:
    """At once through the mail server. ``keep``: a mail the server did not take waits in the outbox for another
    try (True: it counts as on its way). ``keep=False``: ``mailer.MailError`` for the caller. False when there is
    nothing to send or no server."""
    if mail is None or not mailer.configured(db) or _deleted(db, mail.account_id):
        return False
    try:
        letter = letter_of(db, mail, by=by, where=where, days=days, base=base)
    except (nexpost.MailError, ValueError) as exc:
        logger.warning("Mail not sent kind=%s reason=%s", mail.kind, type(exc).__name__)
        if keep:
            return False
        raise mailer.MailError("invalid_email", "This is not a mail address.") from exc
    try:
        mailer.send_letter(db, letter)
    except mailer.MailError:
        if not keep:
            raise
        queue(db, letter)
        logger.info("Mail waits in the outbox kind=%s", mail.kind)
    return True


def send_later(mail: nexkonten.Mail | None, *, by: str = "", where: str = "") -> bool:
    """``send_now`` in the background with a session of its own; False when there is nothing to send."""
    if mail is None:
        return False
    from ..db import SessionLocal
    from . import notices

    def job() -> None:
        with SessionLocal() as db:
            send_now(db, mail, by=by, where=where)

    notices.later(job)
    return True
