"""Accounts: the first is the operator, the others come by invitation or through OIDC.

Setup, signing in, invitations and links for a new password are the shared account module's since it came
(``vendor/nexkonten``, ``services/konten_store.py``, ``routers/auth.py``); what stays here is what nexdiary's own
routes and tests still use: the count, the lock of an account, changing the own password, and the setup code in the
log (the module's).
"""

from __future__ import annotations

import logging
import re
import secrets
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from .. import clock
from ..models import MEMBER, ROLES, SIGN_IN_PASSWORD, Account, Invite, utcnow
from ..security import hash_password, hash_token, verify_password
from ..vendor import nexwasneu
from . import quota

logger = logging.getLogger("nexdiary.auth")

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
#: Enough to catch a typo, not a validation of the address: the mail server has the last word.
EMAIL_PATTERN = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")
#: How long an invitation may run, in days; the one who invites picks within this.
INVITE_DAYS = (1, 7, 30)


class AccountError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def count(db: Session) -> int:
    return int(db.scalar(select(func.count()).select_from(Account)) or 0)


def by_name(db: Session, name: str) -> Account | None:
    return db.scalar(select(Account).where(Account.name == name.strip().lower()))


def check_name(db: Session, name: str) -> str:
    cleaned = name.strip().lower()
    if not NAME_PATTERN.match(cleaned):
        raise AccountError("invalid_account_name", "Use 2 to 64 letters, digits, dots, dashes or underscores.", 422)
    if by_name(db, cleaned) is not None:
        raise AccountError("name_taken", "This name is already taken.", 409)
    return cleaned


def create_with_password(db: Session, name: str, password: str, role: str = MEMBER, *, commit: bool = True) -> Account:
    if role not in ROLES:
        raise ValueError("unknown role")
    account = Account(
        name=check_name(db, name),
        role=role,
        sign_in=SIGN_IN_PASSWORD,
        password_hash=hash_password(password),
        password_changed_at=utcnow(),
        whats_new_seen=nexwasneu.seen_for_new_account(),
        device_key=secrets.token_hex(16),
        storage_limit=quota.default_limit(db),
    )
    db.add(account)
    if commit:
        db.commit()
    else:
        db.flush()
    logger.info("Account created name=%s role=%s sign_in=password", account.name, role)
    return account


def setup_code() -> str:
    """What the first account must bring: ``NEXDIARY_SETUP_TOKEN`` (at least 16 characters), else a code made once per
    process and written to the log (the shared account module's ``setup.setup_code``)."""
    from ..vendor.nexkonten import setup

    return setup.setup_code()


def announce_setup_code(db: Session) -> None:
    """At start, while nobody has set nexdiary up: the code in the log, where only whoever runs the server reads it."""
    from ..vendor.nexkonten import setup
    from .konten_store import KontenStore

    setup.announce_setup(KontenStore(db))


def is_locked(account: Account) -> bool:
    return account.locked_until is not None and account.locked_until > clock.now()


def note_failure(db: Session, account: Account) -> None:
    """A wrong password or code: counted per account, locked after ten, whoever the sender is (the store of the
    shared account module counts the same, ``KontenStore.note_failure``)."""
    from .konten_store import KontenStore

    KontenStore(db).note_failure(account.id)
    db.commit()


def note_success(db: Session, account: Account) -> None:
    account.failed_logins = 0
    account.locked_until = None
    account.last_seen_at = utcnow()
    db.commit()


def check_password(account: Account, password: str) -> bool:
    return account.sign_in == SIGN_IN_PASSWORD and verify_password(password, account.password_hash)


def change_password(db: Session, account: Account, current: str, new: str) -> None:
    if not verify_password(current, account.password_hash):
        raise AccountError("wrong_password", "The current password is wrong.", 401)
    account.password_hash = hash_password(new)
    account.password_changed_at = utcnow()
    db.commit()
    logger.info("Password changed name=%s", account.name)


# --- Invitations ---------------------------------------------------------------------------------------------------


def create_invite(db: Session, by: Account, *, days: int, email: str = "") -> tuple[Invite, str]:
    if days not in INVITE_DAYS:
        raise AccountError("invalid_days", "Choose 1, 7 or 30 days.", 422)
    token = secrets.token_urlsafe(24)
    invite = Invite(
        token_hash=hash_token(token), email=email.strip()[:255], created_by=by.id,
        expires_at=utcnow() + timedelta(days=days),
    )
    db.add(invite)
    db.commit()
    logger.info("Invite created by=%s days=%s", by.name, days)
    return invite, token


def expired(invite: Invite) -> bool:
    return invite.expires_at <= utcnow()


def find_invite(db: Session, token: str) -> Invite | None:
    """A usable invitation: known and not run out."""
    invite = db.scalar(select(Invite).where(Invite.token_hash == hash_token(token)))
    if invite is None or expired(invite):
        return None
    return invite


def consume(db: Session, invite: Invite) -> bool:
    """Takes the invitation away, in the open transaction; False when another request took it first. Of two requests
    at the same moment the database lets exactly one delete the row, so a link is used once whatever the timing."""
    try:
        return int(db.execute(delete(Invite).where(Invite.id == invite.id)).rowcount or 0) == 1
    except OperationalError:
        db.rollback()
        return False


def open_invites(db: Session) -> list[Invite]:
    return list(db.scalars(select(Invite).where(Invite.expires_at > utcnow()).order_by(Invite.created_at)))


def delete_account(db: Session, account_id: int) -> str:
    """An account goes for good, with everything that belongs to it; its name stays reserved (the draft: nobody takes
    over the name of somebody else, ever). Gives the name it had."""
    from ..models import FormerName
    from ..vendor.nexkonten import factor
    from . import attachments, book, capsules, conversions, photos, totp, vault

    row = db.get(Account, account_id)
    if row is None:
        return ""
    name = row.name
    # The database takes the days, notes, values, photos and the data key with it (ON DELETE CASCADE): without the
    # key, any copy of what the person wrote is unreadable for good. The photo files go after the rows.
    gone = photos.uids_of(db, account_id) + capsules.files_of(db, account_id)
    attached = attachments.files_of(db, account_id)
    db.add(FormerName(account_id=None, name=name))
    db.delete(row)
    db.commit()
    # Time capsules stay with the people they are for; only those nobody is left to receive go, with their photos.
    gone += capsules.tidy_after_deletion(db)
    photos.remove_files(gone)
    # The attachments went with the rows; a conversion of one of them stops, their files go.
    conversions.cancel_account(account_id)
    attachments.remove_disk_files(attached)
    vault.shred_leftovers()
    totp.forget_account(account_id)
    factor.drop_waiting(account_id)
    # A book of the person being set stops, a finished one goes with its file.
    book.forget_account(account_id)
    return name
