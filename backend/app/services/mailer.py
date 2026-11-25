"""What is left of nexdiary's own mailer since the shared post module 1.1.0: names, no SMTP.

Every system mail goes through the module now (``vendor/nexpost``: the letters, their sender, logo and language, the
connection to the server, the outbox, the result on the operator's page). This file keeps the names nexdiary's callers
and the test "Bestand" know (it cannot change and catches the mail of "Forgot your password?" at ``_send``):

- ``send_letter(db, letter)``: a letter of the module at once, through ``_send``;
- ``_send(db, message)``: the one place a letter goes out at once, ``nexpost.outbox.deliver_now`` (the message is the
  module's own, with the letter it was written from);
- ``send_test``, ``configured``, ``MailError`` with the codes of before (``mail_off``, ``invalid_email``,
  ``mail_failed``).
"""

from __future__ import annotations

import logging
from email.message import EmailMessage

from sqlalchemy.orm import Session

from ..vendor import nexpost

logger = logging.getLogger("nexdiary.mail")

#: The codes of before, which the routes and the pages know; every other reason of the module counts as the first.
KEPT = ("mail_off", "invalid_email")


class MailError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def configured(db: Session) -> bool:
    from .post_store import PostStore

    return PostStore(db).mail_settings().configured


def _send(db: Session, message: EmailMessage) -> None:
    """At once, through the module (``deliver_now``: its connection, the result on the operator's page)."""
    from .post_store import PostStore

    letter = getattr(message, "letter", None)
    if letter is None:
        raise MailError("mail_failed", "Only letters of the post module go out.")
    try:
        nexpost.outbox.deliver_now(PostStore(db), letter)
    except nexpost.MailError as exc:
        # The reason goes to the log by its kind only: an SMTP answer can quote the address or the credentials.
        cause = exc.__cause__
        logger.warning("Mail not sent reason=%s kind=%s", exc.code, type(cause).__name__ if cause else "-")
        code = exc.code if exc.code in KEPT else "mail_failed"
        raise MailError(code, "The mail server did not take the mail.") from exc
    logger.info("Mail sent kind=%s", letter.kind or "-")


def send_letter(db: Session, letter: nexpost.Letter) -> None:
    """A letter of the shared post module at once. ``MailError`` with ``mail_off``, ``invalid_email`` or
    ``mail_failed``."""
    from .post_store import PostStore

    settings = PostStore(db).mail_settings()
    if not settings.configured:
        raise MailError("mail_off", "No mail server is set up.")
    try:
        written = nexpost.send.message(settings, letter)
    except (nexpost.MailError, ValueError) as exc:
        raise MailError("invalid_email", "This is not a mail address.") from exc
    # The module's own message, carrying the letter it was written from (``_send`` hands the letter on).
    written.letter = letter  # type: ignore[attr-defined]
    _send(db, written)


def send_test(db: Session, to: str, language: str = "en") -> None:
    """The operator's test mail of the module (with the sender's name and the logo), in the language of the page."""
    try:
        letter = nexpost.letters.compose("test", to, language=language, values={})
    except (nexpost.MailError, ValueError) as exc:
        raise MailError("invalid_email", "This is not a mail address.") from exc
    send_letter(db, letter)
