"""The mails of the shared account module, through the shared post module: the account module says what to send
(``nexkonten.Mail``), this builds the link from the public address and the token, writes the letter
(``nexpost.letters``) in the language of the account module's chain (konten 1.2.0, ``language_for``: the account's
own, its browser's, the operator's own, the operator's browser's, else English), and sends it through
the post module (``deliver``: ``nexpost.outbox.deliver_now``, its connection and the result on the operator's page).
Since the plan's E51 nexdiary has no mailer of its own any more: ``configured``, ``deliver``, ``send_test`` and
``MailError`` with the codes of before (``mail_off``, ``invalid_email``, ``mail_failed``) live here.

- ``send_now``: at once (a link somebody waits for: a new address, a forgotten password, the operator's link, an
  invitation). A server that does not take it leaves the letter in the outbox for another try
  (``services/post_store.py``), unless the caller wants to hear it failed (``keep=False``).
- ``send_later``: the same in the background (``notices.later``): a notice (a new username, a changed address, a reset
  second factor) never holds a request up, nor tells by its time whether there was anything to send.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from ..models import Account
from ..vendor import nexkonten, nexpost
from . import settings_service
from .post_store import PostStore

logger = logging.getLogger("nexdiary.mail")

#: The codes of before, which the routes and the pages know; every other reason of the module counts as the last.
KEPT = ("mail_off", "invalid_email")


class MailError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def configured(db: Session) -> bool:
    return PostStore(db).mail_settings().configured


def deliver(db: Session, letter: nexpost.Letter) -> None:
    """A letter of the post module at once (``deliver_now``). ``MailError`` with ``mail_off``, ``invalid_email`` or
    ``mail_failed``."""
    store = PostStore(db)
    if not store.mail_settings().configured:
        raise MailError("mail_off", "No mail server is set up.")
    try:
        nexpost.send.message(store.mail_settings(), letter)
    except (nexpost.MailError, ValueError) as exc:
        raise MailError("invalid_email", "This is not a mail address.") from exc
    try:
        nexpost.outbox.deliver_now(store, letter)
    except nexpost.MailError as exc:
        # The reason goes to the log by its kind only: an SMTP answer can quote the address or the credentials.
        cause = exc.__cause__
        logger.warning("Mail not sent reason=%s kind=%s", exc.code, type(cause).__name__ if cause else "-")
        code = exc.code if exc.code in KEPT else "mail_failed"
        raise MailError(code, "The mail server did not take the mail.") from exc
    logger.info("Mail sent kind=%s", letter.kind or "-")


def send_test(db: Session, to: str, language: str = "en") -> None:
    """The operator's test mail of the module (with the sender's name and the logo), in ``language``."""
    try:
        letter = nexpost.letters.compose("test", to, language=language, values={})
    except (nexpost.MailError, ValueError) as exc:
        raise MailError("invalid_email", "This is not a mail address.") from exc
    deliver(db, letter)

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
    return configured(db) and bool(settings_service.public_url(db))


def language_for(db: Session, account: Account | int | None, page: str = "") -> str:
    """The language of a mail to ``account`` (a row or its id), the same in every app (konten 1.2.0, post 1.2.0):
    its own, its browser's at the last sign-in, the operator's own, the operator's browser's (the oldest operator
    still active), the first the post module has texts for (German, English, French); else English. An invitation to
    somebody without an account passes the inviting person and ``page``, the language of the page it was sent from,
    which comes right after the inviter's own."""
    from .konten_store import KontenStore

    store = KontenStore(db)
    account_id = account.id if isinstance(account, Account) else account
    konto = store.get_account(account_id) if account_id is not None else None
    own = konto.language if konto is not None else ""
    return nexpost.letters.language_for(own, page, *nexkonten.profiles.mail_languages(store, konto))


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
    try (True: it counts as on its way). ``keep=False``: ``MailError`` for the caller. False when there is
    nothing to send or no server."""
    if mail is None or not configured(db) or _deleted(db, mail.account_id):
        return False
    try:
        letter = letter_of(db, mail, by=by, where=where, days=days, base=base)
    except (nexpost.MailError, ValueError) as exc:
        logger.warning("Mail not sent kind=%s reason=%s", mail.kind, type(exc).__name__)
        if keep:
            return False
        raise MailError("invalid_email", "This is not a mail address.") from exc
    try:
        deliver(db, letter)
    except MailError:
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
