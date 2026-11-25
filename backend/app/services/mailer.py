"""Mail through the operator's SMTP server.

Off until the operator enters a server: the link to copy is always enough. ``_send`` is the one place that speaks
SMTP. The mails about an account (invitation, links, notices of a new sign-in, a new username, a changed address, a
reset second factor) are letters of the shared post module, in the account's language with the logo
(``services/kontenpost.py``, ``send_letter``); nexdiary's own (reminders, a removed provider link) stay English.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from sqlalchemy.orm import Session

from ..security import decrypt_secret
from . import settings_service

logger = logging.getLogger("nexdiary.mail")

TIMEOUT = 15
SECURITY = ("starttls", "tls", "none")


class MailError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def configured(db: Session) -> bool:
    values = settings_service.get_all(db)
    return bool(values["smtp_host"] and values["smtp_from"])


def _send(db: Session, message: EmailMessage) -> None:
    values = settings_service.get_all(db)
    if not (values["smtp_host"] and values["smtp_from"]):
        raise MailError("mail_off", "No mail server is set up.")
    host = str(values["smtp_host"])
    port = int(values["smtp_port"])
    security = str(values["smtp_security"])
    # A letter of the shared post module brings its own sender (with the sender's name) and id.
    if "From" not in message:
        message["From"] = str(values["smtp_from"])
    if "Message-ID" not in message:
        message["Message-ID"] = make_msgid(domain=str(values["smtp_from"]).rpartition("@")[2] or None)
    # Required by RFC 5322. smtplib does not add it; without it iCloud, Outlook and Gmail drop the mail silently.
    if "Date" not in message:
        message["Date"] = formatdate(localtime=True)
    context = ssl.create_default_context()
    try:
        if security == "tls":
            server: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=TIMEOUT)
        with server:
            if security == "starttls":
                server.starttls(context=context)
            user = str(values["smtp_user"])
            if user:
                server.login(user, decrypt_secret(str(values["smtp_password_enc"])))
            server.send_message(message)
    except (smtplib.SMTPException, OSError, ssl.SSLError, UnicodeError) as exc:
        # The reason goes to the log by its kind only: an SMTP answer can quote the address or the credentials.
        logger.warning("Mail not sent host=%s reason=%s", host, type(exc).__name__)
        raise MailError("mail_failed", "The mail server did not take the mail.") from exc
    logger.info("Mail sent host=%s", host)


def send_letter(db: Session, letter: object) -> None:
    """A letter of the shared post module (``nexpost.Letter``: the account's mails in its language, with the logo),
    at once through ``_send``, the one place that speaks SMTP. ``MailError`` with ``mail_off``, ``invalid_email`` or
    ``mail_failed``."""
    from ..vendor import nexpost
    from .post_store import PostStore

    settings = PostStore(db).mail_settings()
    if not settings.configured:
        raise MailError("mail_off", "No mail server is set up.")
    try:
        message = nexpost.send.message(settings, letter)  # type: ignore[arg-type]
    except (nexpost.MailError, ValueError) as exc:
        raise MailError("invalid_email", "This is not a mail address.") from exc
    _send(db, message)


def send_test(db: Session, to: str, language: str = "en") -> None:
    """The operator's test mail, as the shared post module writes it (with the sender's name and the logo)."""
    from ..vendor import nexpost

    try:
        letter = nexpost.letters.compose("test", to, language=language, values={})
    except (nexpost.MailError, ValueError) as exc:
        raise MailError("invalid_email", "This is not a mail address.") from exc
    send_letter(db, letter)


def send_message(db: Session, message: EmailMessage) -> None:
    """A mail written elsewhere (the notice of a new sign-in), through the same server."""
    _send(db, message)
