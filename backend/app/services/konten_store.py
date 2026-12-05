"""nexdiary's side of the shared account module ``vendor/nexkonten``: the ``Store`` over its tables.

The module runs setup, invitations, signing in with a password, the profile, a forgotten password, the second factor,
passkeys and the known browsers the same in every nex app; it never sees a database and asks through a ``Store``,
which is this one, over ``users``, ``invites``, ``auth_sessions``, ``passkeys``, ``api_tokens``, ``password_resets``
and the tables the account module brought (``former_names``, ``email_changes``, ``setup_claims``, ``failed_unknown``).
One instance works inside one SQLAlchemy session (one request); the module commits when an outcome is settled and
rolls back when it refuses after a write.

⚠️ **The columns keep their names.** ``users.name`` is the module's ``username`` (and the field ``name`` of every
route), the address is ``email`` with two answers about it: ``email_confirmed`` (it **counts**: every address of
0.12.0) and ``email_proven`` (proven by a link; nexdiary had none before).

⚠️ **Nothing here touches a key.** The diary of a person is sealed with their data key, wrapped with the master key
(``services/vault.py``); neither the name nor the password goes into a key. A new name or a new password changes
nothing of ``user_keys``, and a new account gets its data key when it first needs one (``vault.dek_for``).
"""

from __future__ import annotations

import json
import logging
import secrets
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import clock
from ..config import get_settings
from ..models import (
    MEMBER,
    OPERATOR,
    SIGN_IN_OIDC,
    SIGN_IN_PASSWORD,
    STAGE_FULL,
    Account,
    ApiToken,
    AppCode,
    AppDevice,
    AppPairing,
    AuthSession,
    EmailChange,
    FailedUnknown,
    FormerName,
    PasswordReset,
    SetupClaim,
    utcnow,
)
from ..models import Invite as InviteRow
from ..models import Passkey as PasskeyRow
from ..security import (
    LOCK_MINUTES,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    hash_token,
    verify_password,
)
from ..vendor import nexkonten, nexwasneu
from ..vendor.nexkonten import (
    Access,
    AccountId,
    Event,
    Invite,
    NewAccount,
    Picture,
    Reset,
    Taken,
    names,
)
from ..vendor.nexkonten import Account as KontoAccount
from ..vendor.nexkonten import EmailChange as EmailChangeData
from ..vendor.nexkonten.model2 import KIND_BROWSER, KIND_DEVICE, KIND_WAITING
from ..vendor.nexkonten.model2 import Passkey as PasskeyData
from ..vendor.nexkonten.model2 import Session as SessionData
from ..vendor.nexkonten.model3 import SignInSettings
from . import quota

logger = logging.getLogger("nexdiary.auth")

PROVIDER = "provider"
#: The operator's switches of part 2: "Require a second factor" was nexdiary's ``two_factor_required`` already (on in
#: every installation of 0.12.0, which keeps it through ``db._additions_accounts``); "Passkeys allowed" is new and on.
#: How a paired iPhone or iPad (``app_devices``, module geraete) is named in the lists of the account module.
DEVICE_UID = "device-"
SWITCH_FACTOR_REQUIRED = "two_factor_required"
SWITCH_PASSKEYS = "passkeys_allowed"
#: The authenticator being set up is sealed apart from a confirmed one.
PENDING_TOTP_CONTEXT = "totp-pending"
#: Failures of one account before it rests ``LOCK_MINUTES`` (the draft: ten everywhere; 0.12.0 locked after five).
LOCK_AFTER = 10

#: The codes nexdiary answered with before the module, for scripts and pages of 0.12.0 (the module's own names stay
#: inside; ``AccountError.public_code`` answers with these). The page maps them back (``lib/errors.ts``).
OLD_CODES = {
    "username_invalid": "invalid_account_name",
    "username_taken": "name_taken",
    "email_invalid": "invalid_email",
    "fresh_sign_in_needed": "sign_in_again",
    # The second factor of 0.12.0 named its refusals itself.
    "code_wrong": "totp_code_wrong",
    "enrolment_expired": "totp_enrolment_expired",
    "factor_required": "second_factor_required",
}


def _second_factor_off() -> bool:
    """``NEXDIARY_SECOND_FACTOR_OFF``, the emergency hammer: through the settings (a ``.env`` file counts)."""
    return bool(get_settings().second_factor_off)


def configure() -> None:
    """The module knows nexdiary's name, log and codes from now on. At import and by the tests."""
    nexkonten.configure(
        nexkonten.AppConfig(
            app_name="nexdiary",
            # The setting, not only the environment: NEXDIARY_SETUP_TOKEN may stand in a .env file.
            setup_token=lambda: get_settings().setup_token,
            logger_name="nexdiary.auth",
            error_codes=OLD_CODES,
            second_factor_off=_second_factor_off,
        )
    )


configure()


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def same(one: str | None, other: str | None) -> bool:
    return bool(one) and bool(other) and str(one).casefold() == str(other).casefold()


def has_password(row: Account) -> bool:
    return row.sign_in == SIGN_IN_PASSWORD and bool(row.password_hash)


def offered(row: Account) -> str:
    """The provider's address on offer: not the own one, not one the account declined."""
    offer = row.offered_email or ""
    if not offer or same(row.email, offer) or same(row.declined_email, offer):
        return ""
    return offer


_DUMMY: str | None = None
_DUMMY_LOCK = threading.Lock()


def _dummy_hash() -> str:
    """What ``check_password`` verifies against when there is no account or no password: the answer takes as long
    as for a wrong password and tells nobody which names or addresses exist."""
    global _DUMMY
    with _DUMMY_LOCK:
        if _DUMMY is None:
            _DUMMY = hash_password(secrets.token_urlsafe(24))
    return _DUMMY


#: Whether the provider's picture is fetched in a thread of its own. Tests switch this off and do not wait.
PICTURE_IN_THREAD = True


def theme_of(row: Account) -> str:
    """Light, dark or as the system: nexdiary keeps it in the profile (``profile.mode``); "" when never chosen."""
    mode = (row.profile or {}).get("mode") if isinstance(row.profile, dict) else None
    return mode if mode in nexkonten.profiles.THEMES else ""


def rights_of(row: Account) -> frozenset[str]:
    """What the operator allows the account (``ai_allowed``, ``immich_allowed``), by the module's names."""
    from ..vendor.nexkonten import config as konten_config

    return frozenset(name for name, on in ((konten_config.FEATURE_AI, row.ai_allowed),
                                           (konten_config.FEATURE_IMMICH, row.immich_allowed)) if on)


#: The module's rights (``config.RIGHTS``) and nexdiary's columns for them.
RIGHT_COLUMNS = {"ai": "ai_allowed", "immich": "immich_allowed"}


class KontenStore:
    """``nexkonten.Store`` and the stores of part 2 over nexdiary's tables, inside one session."""

    def __init__(self, db: Session) -> None:
        self.db = db

    # --- Accounts ------------------------------------------------------------------------------------------------
    def _row(self, account_id: AccountId | None) -> Account | None:
        if account_id is None:
            return None
        try:
            return self.db.get(Account, int(account_id))
        except (TypeError, ValueError):
            return None

    def _pending(self, account_id: int) -> str:
        row = self.db.scalar(select(EmailChange).where(EmailChange.account_id == account_id))
        return row.address if row is not None and _aware(row.expires_at) > utcnow() else ""

    def _account(self, row: Account) -> KontoAccount:
        if row.avatar_at is None:
            picture = nexkonten.PICTURE_NONE
        else:
            picture = nexkonten.PICTURE_PROVIDER if row.avatar_source == PROVIDER else nexkonten.PICTURE_OWN
        offer = offered(row)
        return KontoAccount(
            id=row.id,
            username=row.name,
            display_name=row.display_name or "",
            email=row.email or "",
            email_confirmed=bool(row.email_confirmed) if row.email else True,
            email_proven=bool(row.email_proven) and bool(row.email),
            email_source=(nexkonten.EMAIL_PROVIDER if row.email and row.email_source == PROVIDER
                          else nexkonten.EMAIL_OWN),
            pending_email=self._pending(row.id),
            has_password=has_password(row),
            blocked=row.out,
            operator=row.role == OPERATOR,
            picture=picture,
            language=row.language or "",
            # konten 1.2.0: the browser's language at the last sign-in (a column of its own since then, "" before).
            browser_language=row.browser_language or "",
            offered_email=offer,
            offered_email_provider=(row.offered_email_provider or "") if offer else "",
            declined_email=row.declined_email or "",
            password_changed_at=_aware(row.password_changed_at) if row.password_changed_at else None,
            blocked_at=_aware(row.blocked_at) if row.blocked_at else None,
            deleted_at=_aware(row.deleted_at) if row.deleted_at else None,
            theme=theme_of(row),
            storage_limit=row.storage_limit,
            rights=rights_of(row),
        )

    def set_offered_email(self, account_id: AccountId, address: str, provider: str = "") -> None:
        row = self._row(account_id)
        if row is None:
            return
        row.offered_email = address
        row.offered_email_provider = provider[:80] if address else ""
        self.db.flush()

    def set_declined_email(self, account_id: AccountId, address: str) -> None:
        row = self._row(account_id)
        if row is None:
            return
        row.declined_email = address
        self.db.flush()

    def count_accounts(self) -> int:
        return int(self.db.scalar(select(func.count()).select_from(Account)) or 0)

    def get_account(self, account_id: AccountId) -> KontoAccount | None:
        row = self._row(account_id)
        return self._account(row) if row is not None else None

    def find_by_username(self, username: str) -> list[KontoAccount]:
        wanted = (username or "").strip().lower()
        if not wanted:
            return []
        rows = self.db.scalars(select(Account).where(func.lower(Account.name) == wanted))
        return [self._account(row) for row in rows]

    def find_by_email(self, address: str) -> list[KontoAccount]:
        wanted = (address or "").strip().lower()
        if not wanted:
            return []
        rows = self.db.scalars(select(Account).where(func.lower(Account.email) == wanted))
        return [self._account(row) for row in rows]

    def name_reserved(self, username: str, except_id: AccountId | None) -> bool:
        query = select(FormerName.id).where(func.lower(FormerName.name) == (username or "").strip().lower())
        if except_id is not None:
            query = query.where(or_(FormerName.account_id.is_(None), FormerName.account_id != int(except_id)))
        return self.db.scalar(query.limit(1)) is not None

    def find_by_former_name(self, username: str) -> list[KontoAccount]:
        ids = set(
            self.db.scalars(
                select(FormerName.account_id).where(
                    func.lower(FormerName.name) == (username or "").strip().lower(), FormerName.account_id.is_not(None)
                )
            )
        )
        return [account for account in (self.get_account(i) for i in ids) if account is not None]

    def display_name_taken(self, display_name: str, except_id: AccountId | None) -> bool:
        wanted = names.display_key(display_name)
        if not wanted:
            return False
        rows = self.db.execute(select(Account.id, Account.display_name).where(Account.display_name != ""))
        other = int(except_id) if except_id is not None else None
        return any(row.id != other and names.display_key(row.display_name) == wanted for row in rows)

    def _flush(self) -> None:
        """Writes what waits; a unique index that refuses becomes ``Taken``."""
        try:
            self.db.flush()
        except IntegrityError as exc:
            self.db.rollback()
            raise Taken("email" if "email" in str(exc.orig) else "username") from exc

    def add_account(self, new: NewAccount) -> AccountId:
        """A new account with a password (setup, invitation). No data key yet: the vault makes it at the first need,
        wrapped with the master key, as for every account."""
        if new.display_name and self.display_name_taken(new.display_name, None):
            raise Taken("display_name")
        if self.find_by_username(new.username) or self.name_reserved(new.username, None):
            raise Taken("username")
        address = new.email or ""
        row = Account(
            name=new.username,
            display_name=new.display_name,
            email=address,
            email_confirmed=bool(address and new.email_confirmed),
            email_proven=bool(address and new.email_proven),
            email_source="",
            role=OPERATOR if new.operator else MEMBER,
            sign_in=SIGN_IN_PASSWORD if new.password else SIGN_IN_OIDC,
            password_hash=hash_password(new.password) if new.password else "",
            password_changed_at=utcnow() if new.password else None,
            language=new.language or "",
            browser_language=new.browser_language or "",
            whats_new_seen=nexwasneu.seen_for_new_account(),
            device_key=secrets.token_hex(16),
            storage_limit=quota.default_limit(self.db),
            # Light, dark or as the system lives in the profile; a new account starts with "system" (E45).
            profile={"mode": new.theme if new.theme in nexkonten.profiles.THEMES else nexkonten.profiles.THEME_DEFAULT},
        )
        self.db.add(row)
        self._flush()
        logger.info("Account created name=%s role=%s sign_in=%s", row.name, row.role, row.sign_in)
        return row.id

    def set_username(self, account_id: AccountId, username: str) -> None:
        """The new name; the old one becomes a former name of the account, reserved for good. Nothing in nexdiary hangs
        on the name (days, notes, photos, shares, capsules, the family question, tokens, passkeys and the data key all
        carry the id), so nothing else moves."""
        row = self._row(account_id)
        if row is None:
            return
        old = row.name
        if any(other.id != row.id for other in self.find_by_username(username)):
            raise Taken("username")
        row.name = username
        self._flush()
        if old.lower() != username.lower():
            self.db.add(FormerName(account_id=row.id, name=old))
            self.db.flush()

    def set_display_name(self, account_id: AccountId, display_name: str) -> None:
        if display_name and self.display_name_taken(display_name, account_id):
            raise Taken("display_name")
        row = self._row(account_id)
        if row is not None:
            row.display_name = display_name
            self.db.flush()

    def set_email(self, account_id: AccountId, address: str, *, confirmed: bool, proven: bool, source: str) -> None:
        row = self._row(account_id)
        if row is None:
            return
        row.email = address
        row.email_confirmed = bool(address) and confirmed
        row.email_proven = bool(address) and proven
        row.email_source = PROVIDER if address and source == nexkonten.EMAIL_PROVIDER else ""
        if address and same(row.offered_email, address):
            row.offered_email = ""
            row.offered_email_provider = ""
        self._flush()

    def set_language(self, account_id: AccountId, language: str) -> None:
        row = self._row(account_id)
        if row is not None:
            row.language = language
            self.db.flush()

    def set_browser_language(self, account_id: AccountId, language: str) -> None:
        """konten 1.2.0: the language of the browser the account was last seen with; written, not committed."""
        row = self._row(account_id)
        if row is not None:
            row.browser_language = language
            self.db.flush()

    def first_operator(self) -> KontoAccount | None:
        """konten 1.2.0: the operator who stands for the server (the language of a mail to somebody who chose none):
        the oldest (lowest id) who is neither blocked nor deleted."""
        row = self.db.scalar(
            select(Account).where(Account.role == OPERATOR, Account.in_use()).order_by(Account.id).limit(1))
        return self._account(row) if row is not None else None

    # --- Passwords, failures, sessions ---------------------------------------------------------------------------
    def check_password(self, account_id: AccountId | None, password: str) -> bool:
        row = self._row(account_id)
        if row is None or not has_password(row):
            verify_password(password or "", _dummy_hash())
            return False
        return verify_password(password or "", row.password_hash)

    def set_password(self, account_id: AccountId, password: str) -> None:
        """A new password: the data key stays as it is (wrapped with the master key, never with the password)."""
        row = self._row(account_id)
        if row is None:
            return
        row.password_hash = hash_password(password)
        row.sign_in = SIGN_IN_PASSWORD
        row.failed_logins = 0
        row.locked_until = None
        row.password_changed_at = utcnow()
        self.db.flush()

    def is_locked(self, account_id: AccountId) -> bool:
        row = self._row(account_id)
        return bool(row and row.locked_until is not None and _aware(row.locked_until) > clock.now())

    def note_failure(self, account_id: AccountId | None) -> None:
        """A wrong password at the account; after ``LOCK_AFTER`` locked for ``LOCK_MINUTES``. Without an account the
        same work on the counter row: as costly, the time tells nothing."""
        row = self._row(account_id)
        if row is None:
            counted = self.db.execute(update(FailedUnknown).where(FailedUnknown.id == 1)
                                      .values(count=FailedUnknown.count + 1))
            if not counted.rowcount:  # type: ignore[attr-defined]
                self.db.add(FailedUnknown(id=1, count=1))
            self.db.flush()
            return
        row.failed_logins = (row.failed_logins or 0) + 1
        if row.failed_logins >= LOCK_AFTER:
            row.locked_until = clock.now() + timedelta(minutes=LOCK_MINUTES)
            row.failed_logins = 0
            logger.warning("Account locked after %s failures name=%s minutes=%s", LOCK_AFTER, row.name, LOCK_MINUTES)
        else:
            logger.warning("Check failed name=%s (%s of %s before lockout)", row.name, row.failed_logins, LOCK_AFTER)
        self.db.flush()

    def note_success(self, account_id: AccountId) -> None:
        row = self._row(account_id)
        if row is not None:
            row.failed_logins = 0
            row.locked_until = None
            row.last_seen_at = utcnow()
            self.db.flush()

    def end_sessions(self, account_id: AccountId) -> None:
        """A new password from a link: every browser session and every sign-in waiting for its code ends, and no
        browser counts as known any more. API tokens, passkeys and the devices for web push stay."""
        from ..vendor.nexkonten import factor
        from . import totp

        self.db.execute(delete(AuthSession).where(AuthSession.account_id == int(account_id),
                                                  AuthSession.kind != KIND_DEVICE))
        totp.forget_account(int(account_id))
        factor.drop_waiting(int(account_id))
        self.renew_device_key(account_id)

    def list_access(self, account_id: AccountId) -> list[Access]:
        """"These devices still have access": paired iPhones and iPads (module geraete, named as it names them), API
        tokens (their names are sealed with the owner's data key, so they show by their prefix) and passkeys. Devices
        for web push read nothing and stay under Reminders."""
        from . import geraete

        devices = self.db.scalars(
            select(AppDevice).where(AppDevice.account_id == int(account_id)).order_by(AppDevice.created_at)
        )
        found = [Access(f"{DEVICE_UID}{row.id}", nexkonten.ACCESS_DEVICE, geraete.describe(row), row.last_seen_at)
                 for row in devices]
        tokens = self.db.scalars(
            select(ApiToken).where(ApiToken.account_id == int(account_id), ApiToken.blocked_at.is_(None))
            .order_by(ApiToken.created_at)
        )
        found += [Access(f"token-{row.id}", nexkonten.ACCESS_API_KEY, f"{row.prefix}…", row.last_used_at)
                  for row in tokens]
        found += [Access(key.uid, nexkonten.ACCESS_PASSKEY, key.name, key.last_used_at)
                  for key in self.passkeys_of(account_id)]
        return found

    def revoke_access(self, account_id: AccountId) -> int:
        gone = int(self.db.execute(delete(AppDevice).where(AppDevice.account_id == int(account_id))).rowcount or 0)  # type: ignore[attr-defined]
        gone += int(self.db.execute(delete(ApiToken).where(ApiToken.account_id == int(account_id))).rowcount or 0)  # type: ignore[attr-defined]
        gone += self.remove_passkeys(account_id)
        # A QR code nobody scanned yet, or a code of the sign-in in the browser, would bring a device right back.
        self.db.execute(delete(AppPairing).where(AppPairing.account_id == int(account_id)))
        self.db.execute(delete(AppCode).where(AppCode.account_id == int(account_id)))
        return gone

    def second_factor(self, account_id: AccountId) -> str:
        """The module's answer (``factor.state``, which asks ``provider_checks_factor``)."""
        row = self._row(account_id)
        if row is None or nexkonten.factor.switched_off():
            return nexkonten.SECOND_FACTOR_NONE
        if row.totp_secret_enc:
            # Also a seed that does not open any more: the second factor fails closed.
            return nexkonten.SECOND_FACTOR_ACTIVE
        return nexkonten.factor.state(self, account_id)

    def provider_checks_factor(self, account_id: AccountId) -> bool:
        """konten 1.4.0 (E70, the same in every app): ``common.factor_spared``. Where the operator asks a second factor
        of everybody, an account without a password owes one too, a passkey; spared is only such an account where no
        passkey can be added here (passkeys switched off, or no public https address: the address entered counts, a
        request's own does not). A session through a provider whose entry checks the factor is the route's
        ``provider_checked=``. An account linked to trusted providers only (every entry it is linked to checks the
        second factor itself, ``trusted_providers_only``) is spared too: its devices and keys as its sign-ins."""
        from . import passkeys

        account = self.get_account(account_id)
        if account is None:
            return False
        possible = self.passkeys_allowed() and passkeys.available(self.db)
        return nexkonten.common.factor_spared(account, passkeys_possible=possible,
                                              trusted_providers_only=self.trusted_providers_only(account_id))

    def trusted_providers_only(self, account_id: AccountId) -> bool:
        """The account is linked to at least one provider, and every entry it is linked to checks the second factor
        itself (``trusts_second_factor``)."""
        from ..models import OidcLink, OidcProvider

        trusts = list(self.db.scalars(
            select(OidcProvider.trusts_second_factor)
            .join(OidcLink, OidcLink.provider_id == OidcProvider.id)
            .where(OidcLink.account_id == int(account_id))
        ))
        return bool(trusts) and all(trusts)

    # --- Pictures ------------------------------------------------------------------------------------------------
    def set_provider_picture(self, account_id: AccountId, picture: Picture) -> bool:
        """Through nexdiary's own picture handling like an upload, and only while the account has none (one statement
        with that condition)."""
        from . import avatars

        try:
            webp = avatars.make(picture.data)
        except avatars.AvatarError:
            return False
        result = self.db.execute(
            update(Account)
            .where(Account.id == int(account_id), Account.avatar_at.is_(None))
            .values(avatar=webp, avatar_at=utcnow(), avatar_source=PROVIDER)
        )
        self._refresh(account_id)
        return int(result.rowcount or 0) == 1  # type: ignore[attr-defined]

    def _refresh(self, account_id: AccountId) -> None:
        row = self.db.get(Account, int(account_id))
        if row is not None:
            self.db.expire(row)

    # --- Invitations ---------------------------------------------------------------------------------------------
    def find_invite(self, key: str) -> Invite | None:
        """The invitation of a link, also when it ran out (``expires_at`` says so); None when unknown or used."""
        if not key:
            return None
        row = self.db.scalar(select(InviteRow).where(InviteRow.token_hash == hash_token(key)))
        if row is None:
            return None
        return Invite(
            key=key,
            id=row.id,
            email=row.email or "",
            display_name=row.display_name or "",
            username="",
            expires_at=_aware(row.expires_at),
            rights=row,
        )

    def consume_invite(self, invite: Invite) -> bool:
        gone = self.db.execute(delete(InviteRow).where(InviteRow.id == int(invite.id)))
        return int(gone.rowcount or 0) == 1  # type: ignore[attr-defined]

    def accept_invite(self, account_id: AccountId, invite: Invite) -> None:
        """A nexdiary invitation brings no rights (every account is a member with its own diary): nothing to add."""
        del account_id, invite

    # --- Address changes ----------------------------------------------------------------------------------------
    def start_email_change(self, account_id: AccountId, address: str, token: str, expires_at: datetime) -> None:
        self.db.execute(delete(EmailChange).where(EmailChange.account_id == int(account_id)))
        self.db.add(EmailChange(account_id=int(account_id), address=address, token_hash=hash_token(token),
                                expires_at=expires_at))
        self.db.flush()

    def find_email_change(self, token: str) -> EmailChangeData | None:
        if not token:
            return None
        row = self.db.scalar(select(EmailChange).where(EmailChange.token_hash == hash_token(token)))
        if row is None:
            return None
        return EmailChangeData(id=row.id, account_id=row.account_id, address=row.address,
                               expires_at=_aware(row.expires_at))

    def consume_email_change(self, change: EmailChangeData) -> bool:
        gone = self.db.execute(delete(EmailChange).where(EmailChange.id == int(change.id)))
        return int(gone.rowcount or 0) == 1  # type: ignore[attr-defined]

    def drop_email_change(self, account_id: AccountId) -> None:
        self.db.execute(delete(EmailChange).where(EmailChange.account_id == int(account_id)))
        self.db.flush()

    # --- Links for a new password --------------------------------------------------------------------------------
    def start_reset(
        self, account_id: AccountId, token: str, expires_at: datetime, *, created_by: AccountId | None, origin: str
    ) -> None:
        # One open link per account: an earlier one stops counting (as 0.12.0).
        self.db.execute(delete(PasswordReset).where(PasswordReset.account_id == int(account_id)))
        self.db.add(
            PasswordReset(
                token_hash=hash_token(token),
                account_id=int(account_id),
                created_by=int(created_by) if created_by is not None else None,
                expires_at=expires_at,
                origin=origin,
            )
        )
        self.db.flush()

    def find_reset(self, token: str) -> Reset | None:
        if not token:
            return None
        row = self.db.scalar(select(PasswordReset).where(PasswordReset.token_hash == hash_token(token)))
        if row is None:
            return None
        return Reset(id=row.id, account_id=row.account_id, expires_at=_aware(row.expires_at),
                     created_by=row.created_by, origin=row.origin or nexkonten.RESET_SELF)

    def consume_reset(self, reset: Reset) -> bool:
        gone = self.db.execute(delete(PasswordReset).where(PasswordReset.id == int(reset.id)))
        return int(gone.rowcount or 0) == 1  # type: ignore[attr-defined]

    def drop_resets(self, account_id: AccountId, *, origin: str | None = None) -> None:
        conditions = [PasswordReset.account_id == int(account_id)]
        if origin is not None:
            conditions.append(PasswordReset.origin == origin)
        self.db.execute(delete(PasswordReset).where(*conditions))

    def claim_setup(self) -> bool:
        try:
            self.db.add(SetupClaim(id=1))
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            return False
        return True

    # --- After the commit ----------------------------------------------------------------------------------------
    def notify(self, event: Event) -> None:
        """A password set through a link leaves the list "These devices still have access" for the next sign-in, and
        after the operator's or the server's link the notice that somebody else made it."""
        if event.kind == nexkonten.EVENT_PASSWORD_SET:
            origin = str(event.details.get("origin") or nexkonten.RESET_SELF)
            row = self._row(event.account_id)
            if row is not None:
                row.new_password_origin = origin
                row.password_reset_notice = origin != nexkonten.RESET_SELF
                self.db.commit()
        elif event.kind == nexkonten.EVENT_RENAMED:
            logger.info("Username changed account_id=%s", event.account_id)

    # === Part 2: second factor, passkeys, sessions, pictures ========================================================

    # --- Second factor -------------------------------------------------------------------------------------------
    def totp_seed(self, account_id: AccountId) -> str | None:
        """The seed of the account's authenticator, opened; sealed as in 0.12.0 (``totp.seal_seed``), so that every
        authenticator app set up before keeps working."""
        from . import totp

        row = self._row(account_id)
        if row is None or not row.totp_secret_enc:
            return None
        try:
            return totp.open_seed(row.totp_secret_enc)
        except totp.SeedUnreadable:
            logger.error("Second factor seed unreadable name=%s (secret.key changed?)", row.name)
            return None

    def set_totp(self, account_id: AccountId, seed: str | None) -> None:
        from . import totp

        row = self._row(account_id)
        if row is None:
            return
        if seed:
            row.totp_secret_enc = totp.seal_seed(seed)
        else:
            row.totp_secret_enc = ""
            row.totp_last_step = 0
        self.db.flush()

    def pending_totp(self, account_id: AccountId) -> tuple[str, datetime] | None:
        row = self._row(account_id)
        if row is None or not row.totp_pending or row.totp_pending_until is None:
            return None
        seed = decrypt_secret(row.totp_pending, PENDING_TOTP_CONTEXT)
        return (seed, _aware(row.totp_pending_until)) if seed else None

    def set_pending_totp(self, account_id: AccountId, seed: str | None, until: datetime | None) -> None:
        row = self._row(account_id)
        if row is None:
            return
        row.totp_pending = encrypt_secret(seed, PENDING_TOTP_CONTEXT) if seed and until else ""
        row.totp_pending_until = until if seed and until else None
        self.db.flush()

    def claim_step(self, account_id: AccountId, step: int) -> bool:
        """``users.totp_last_step``, as 0.12.0: one statement that only moves forward."""
        result = self.db.execute(
            update(Account)
            .where(Account.id == int(account_id), Account.totp_last_step < step)
            .values(totp_last_step=step)
        )
        self._refresh(account_id)
        return int(result.rowcount or 0) == 1  # type: ignore[attr-defined]

    def recovery_hashes(self, account_id: AccountId) -> list[str]:
        from . import totp

        row = self._row(account_id)
        return totp.load_recovery(row.totp_recovery) if row is not None else []

    def set_recovery(self, account_id: AccountId, hashes: list[str]) -> None:
        row = self._row(account_id)
        if row is not None:
            row.totp_recovery = json.dumps(list(hashes)) if hashes else ""
            self.db.flush()

    def claim_recovery(self, account_id: AccountId, stored: str) -> bool:
        """The code goes with one statement that only succeeds against the list it was read from: two requests with
        the same code at once, one of them wins."""
        row = self._row(account_id)
        if row is None:
            return False
        before = row.totp_recovery or ""
        hashes = self.recovery_hashes(account_id)
        if stored not in hashes:
            return False
        remaining = [entry for entry in hashes if entry != stored]
        result = self.db.execute(
            update(Account)
            .where(Account.id == int(account_id), Account.totp_recovery == before)
            .values(totp_recovery=json.dumps(remaining))
        )
        self._refresh(account_id)
        return int(result.rowcount or 0) == 1  # type: ignore[attr-defined]

    def recovery_key(self) -> bytes:
        """The key of 0.12.0 (``totp.hash_recovery``): its ``h1:`` codes keep counting unchanged."""
        from . import totp

        return totp.recovery_key()

    def factor_required(self) -> bool:
        from . import settings_service

        return bool(settings_service.get(self.db, SWITCH_FACTOR_REQUIRED))

    # --- Passkeys ------------------------------------------------------------------------------------------------
    def passkeys_allowed(self) -> bool:
        from . import settings_service

        return bool(settings_service.get(self.db, SWITCH_PASSKEYS))

    @staticmethod
    def _passkey(row: PasskeyRow) -> PasskeyData:
        return PasskeyData(
            uid=row.uid,
            account_id=row.user_id,
            credential_id=bytes(row.credential_id),
            public_key=bytes(row.public_key),
            sign_count=row.sign_count,
            name=row.name,
            created_at=_aware(row.created_at),
            last_used_at=_aware(row.last_used_at) if row.last_used_at else None,
        )

    def passkeys_of(self, account_id: AccountId) -> list[PasskeyData]:
        rows = self.db.scalars(
            select(PasskeyRow).where(PasskeyRow.user_id == int(account_id)).order_by(PasskeyRow.created_at)
        )
        return [self._passkey(row) for row in rows]

    def find_passkey(self, credential_id: bytes) -> PasskeyData | None:
        row = self.db.scalar(select(PasskeyRow).where(PasskeyRow.credential_id == credential_id))
        return self._passkey(row) if row is not None else None

    def add_passkey(self, passkey: PasskeyData) -> None:
        self.db.add(
            PasskeyRow(
                uid=passkey.uid,
                user_id=int(passkey.account_id),
                credential_id=passkey.credential_id,
                public_key=passkey.public_key,
                sign_count=passkey.sign_count,
                name=passkey.name[:64],
                created_at=passkey.created_at,
            )
        )
        self.db.flush()

    def claim_counter(self, uid: str, old: int, new: int) -> bool:
        result = self.db.execute(
            update(PasskeyRow).where(PasskeyRow.uid == uid, PasskeyRow.sign_count == old)
            .values(sign_count=new, last_used_at=utcnow())
        )
        return int(result.rowcount or 0) == 1  # type: ignore[attr-defined]

    def remove_passkey(self, account_id: AccountId, uid: str) -> bool:
        result = self.db.execute(
            delete(PasskeyRow).where(PasskeyRow.user_id == int(account_id), PasskeyRow.uid == uid)
        )
        return int(result.rowcount or 0) == 1  # type: ignore[attr-defined]

    def remove_passkeys(self, account_id: AccountId) -> int:
        gone = self.db.execute(delete(PasskeyRow).where(PasskeyRow.user_id == int(account_id)))
        return int(gone.rowcount or 0)  # type: ignore[attr-defined]

    def user_handle(self, account_id: AccountId) -> bytes:
        """``users.passkey_handle`` as 0.12.0 made it (hex): its passkeys keep their handle."""
        row = self._row(account_id)
        if row is None:
            raise LookupError(account_id)
        if not row.passkey_handle:
            row.passkey_handle = secrets.token_hex(32)
            self.db.flush()
        return bytes.fromhex(row.passkey_handle)

    # --- Sessions ------------------------------------------------------------------------------------------------
    @staticmethod
    def _session(row: AuthSession) -> SessionData:
        return SessionData(
            uid=row.uid or f"s{row.id}",
            account_id=row.account_id,
            kind=row.kind or KIND_BROWSER,
            created_at=_aware(row.created_at),
            expires_at=_aware(row.expires_at),
            last_seen_at=_aware(row.last_seen_at) if row.last_seen_at else None,
            remember=bool(row.remember),
            stage=row.stage or STAGE_FULL,
            provider_checked=bool(row.provider_checked),
            label=row.user_agent or "",
            address=row.ip or "",
        )

    @staticmethod
    def _device(row: AppDevice) -> SessionData:
        """A paired iPhone or iPad in the list of signed-in devices: it has no end of its own (it goes after a year
        unused, module geraete), named as the module names it."""
        from . import geraete

        created = _aware(row.created_at)
        return SessionData(
            uid=f"{DEVICE_UID}{row.id}",
            account_id=row.account_id,
            kind=KIND_DEVICE,
            created_at=created,
            expires_at=created + timedelta(days=36500),
            last_seen_at=_aware(row.last_seen_at) if row.last_seen_at else None,
            label=geraete.describe(row),
        )

    def add_session(self, session: SessionData, token_hash: str) -> None:
        self.db.add(
            AuthSession(
                token_hash=token_hash,
                uid=session.uid[:32],
                account_id=int(session.account_id),
                created_at=session.created_at,
                expires_at=session.expires_at,
                last_seen_at=session.last_seen_at or session.created_at,
                ip=session.address[:64],
                user_agent=session.label[:255],
                provider_checked=session.provider_checked,
                remember=session.remember,
                stage=session.stage,
                kind=session.kind,
            )
        )
        self.db.flush()

    def session_by_hash(self, token_hash: str) -> SessionData | None:
        row = self.db.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash))
        return self._session(row) if row is not None else None

    def _by_uid(self, uid: str) -> AuthSession | None:
        if uid.startswith("s") and uid[1:].isdigit():
            return self.db.get(AuthSession, int(uid[1:]))
        return self.db.scalar(select(AuthSession).where(AuthSession.uid == uid))

    def touch_session(self, uid: str, last_seen_at: datetime, expires_at: datetime) -> None:
        if uid.startswith(DEVICE_UID):
            return
        row = self._by_uid(uid)
        if row is not None:
            row.last_seen_at = last_seen_at
            row.expires_at = expires_at
            self.db.flush()

    def set_stage(self, uid: str, stage: str) -> None:
        row = self._by_uid(uid)
        if row is not None:
            row.stage = stage
            self.db.flush()

    def sessions_of(self, account_id: AccountId) -> list[SessionData]:
        rows = self.db.scalars(
            select(AuthSession).where(AuthSession.account_id == int(account_id), AuthSession.expires_at > utcnow(),
                                      AuthSession.stage == STAGE_FULL, AuthSession.kind != KIND_WAITING)
        )
        devices = self.db.scalars(select(AppDevice).where(AppDevice.account_id == int(account_id)))
        return [self._session(row) for row in rows] + [self._device(row) for row in devices]

    def end_session(self, account_id: AccountId, uid: str) -> bool:
        if uid.startswith(DEVICE_UID):
            number = uid[len(DEVICE_UID):]
            if not number.isdigit():
                return False
            result = self.db.execute(delete(AppDevice).where(AppDevice.id == int(number),
                                                             AppDevice.account_id == int(account_id)))
            return int(result.rowcount or 0) == 1  # type: ignore[attr-defined]
        row = self._by_uid(uid)
        if row is None or row.account_id != int(account_id):
            return False
        self.db.delete(row)
        self.db.flush()
        return True

    def end_everywhere(self, account_id: AccountId, keep_uid: str | None) -> int:
        """Browsers, waiting sign-ins and paired iPhones and iPads (module geraete, K6); API tokens, passkeys and the
        devices for web push stay."""
        from ..vendor.nexkonten import factor
        from . import totp

        keep = self._by_uid(keep_uid) if keep_uid else None
        statement = delete(AuthSession).where(AuthSession.account_id == int(account_id))
        if keep is not None:
            statement = statement.where(AuthSession.id != keep.id)
        gone = int(self.db.execute(statement).rowcount or 0)  # type: ignore[attr-defined]
        gone += int(self.db.execute(delete(AppDevice).where(AppDevice.account_id == int(account_id))).rowcount or 0)  # type: ignore[attr-defined]
        totp.forget_account(int(account_id))
        factor.drop_waiting(int(account_id))
        return gone

    def device_key(self, account_id: AccountId) -> str:
        row = self._row(account_id)
        if row is None:
            raise LookupError(account_id)
        if not row.device_key:
            row.device_key = secrets.token_hex(16)
            self.db.flush()
        return row.device_key

    def renew_device_key(self, account_id: AccountId) -> None:
        row = self._row(account_id)
        if row is not None:
            row.device_key = secrets.token_hex(16)
            self.db.flush()

    # --- Pictures (part 2) ---------------------------------------------------------------------------------------
    def picture_of(self, account_id: AccountId) -> tuple[bytes, datetime] | None:
        row = self._row(account_id)
        if row is None or row.avatar_at is None or not row.avatar:
            return None
        return bytes(row.avatar), _aware(row.avatar_at)

    def set_picture(self, account_id: AccountId, data: bytes, at: datetime, source: str) -> None:
        row = self._row(account_id)
        if row is not None:
            row.avatar = data
            row.avatar_at = at
            row.avatar_source = PROVIDER if source == PROVIDER else ""
            self.db.flush()

    def remove_picture(self, account_id: AccountId) -> None:
        row = self._row(account_id)
        if row is not None:
            row.avatar = None
            row.avatar_at = None
            row.avatar_source = ""
            self.db.flush()

    # --- Transaction ---------------------------------------------------------------------------------------------
    # --- The operator's functions, the theme, the sign-in settings (konten 1.1.0) -------------------------------
    def active_operators(self) -> int:
        return int(self.db.scalar(
            select(func.count()).select_from(Account).where(
                Account.role == OPERATOR, Account.blocked_at.is_(None), Account.deleted_at.is_(None))) or 0)

    def set_operator(self, account_id: AccountId, operator: bool) -> None:
        row = self._row(account_id)
        if row is not None:
            row.role = OPERATOR if operator else MEMBER
            self.db.flush()

    def set_blocked(self, account_id: AccountId, at: datetime | None) -> None:
        row = self._row(account_id)
        if row is None:
            return
        row.blocked_at = at
        if at is None:
            row.failed_logins = 0
            row.locked_until = None
        self.db.flush()

    def set_deleted(self, account_id: AccountId, at: datetime | None) -> None:
        row = self._row(account_id)
        if row is not None:
            row.deleted_at = at
            self.db.flush()

    def shut_out(self, account_id: AccountId) -> None:
        """Blocked or deleted: every session ends (browsers, devices for web push stay registered but nothing signs
        in), sign-ins waiting for their code go, known browsers are known no more, and so do the QR codes and the
        one-time codes of the app nobody used yet (as nextasks). Paired iPhones and iPads rest: they stay and are
        refused while the account is out (``nexgeraete`` answers ``account_blocked``), and work again once it is
        back. API tokens are refused while the account is out (``services/apitokens.authenticate``)."""
        from ..vendor.nexkonten import factor
        from . import totp

        self.db.execute(delete(AuthSession).where(AuthSession.account_id == int(account_id)))
        self.db.execute(delete(AppPairing).where(AppPairing.account_id == int(account_id)))
        self.db.execute(delete(AppCode).where(AppCode.account_id == int(account_id)))
        totp.forget_account(int(account_id))
        factor.drop_waiting(int(account_id))
        self.renew_device_key(account_id)
        row = self._row(account_id)
        if row is not None and row.deleted_at is not None:
            # A deleted account has no valid link for a new password, not even the operator's (it held for a blocked
            # one, the draft; before 1.1.0 the links went with the account).
            self.db.execute(delete(PasswordReset).where(PasswordReset.account_id == int(account_id)))

    def on_shut_out(self, account: KontoAccount) -> None:
        """konten 1.1.0 (E38): the account went out. No push goes to it (``push.send_to_person`` asks ``out``; its
        browsers stay signed up) and nexdiary asks its Immich nothing more. nexdiary has no other sync of its own."""
        from . import immich_store as immich

        immich.hold(int(account.id))
        logger.info("Pushes and Immich held account_id=%s", account.id)

    def on_back(self, account: KontoAccount) -> None:
        """The account can sign in again: pushes and Immich as before."""
        from . import immich_store as immich

        immich.release(int(account.id))
        logger.info("Pushes and Immich resumed account_id=%s", account.id)

    def deleted_before(self, moment: datetime) -> list[AccountId]:
        return list(self.db.scalars(
            select(Account.id).where(Account.deleted_at.is_not(None), Account.deleted_at <= moment)))

    def purge_account(self, account_id: AccountId) -> None:
        """Gone for good after its 30 days, as deleting was before 1.1.0 (``accounts.delete_account``: the days,
        notes, photos and the data key go; time capsules stay with the people they are for; the name stays
        reserved)."""
        from ..vendor import nexverbinden
        from . import accounts
        from .verbinden_store import CONFIG, VerbindenStore

        # Its connections with other nex apps rested while it was deleted; now the partners hear the end (module
        # verbinden, revoked later where a partner cannot be reached), before the rows go with the account.
        nexverbinden.end_all(VerbindenStore(self.db), CONFIG, int(account_id), datetime.now(UTC))
        name = accounts.delete_account(self.db, int(account_id))
        logger.warning("Deleted account removed for good name=%s", name)

    def set_storage_limit(self, account_id: AccountId, limit: int | None) -> None:
        row = self._row(account_id)
        if row is not None:
            row.storage_limit = limit
            self.db.flush()

    def set_right(self, account_id: AccountId, right: str, allowed: bool) -> None:
        row = self._row(account_id)
        column = RIGHT_COLUMNS.get(right)
        if row is not None and column is not None:
            setattr(row, column, bool(allowed))
            self.db.flush()

    def set_theme(self, account_id: AccountId, theme: str) -> None:
        row = self._row(account_id)
        if row is not None:
            row.profile = {**(row.profile if isinstance(row.profile, dict) else {}), "mode": theme}
            self.db.flush()

    def sign_in_settings(self) -> SignInSettings:
        from . import settings_service

        return SignInSettings(
            password_login=bool(settings_service.get(self.db, "password_login")),
            factor_required=self.factor_required(),
            passkeys_allowed=self.passkeys_allowed(),
        )

    def save_sign_in_settings(self, settings: SignInSettings) -> None:
        from . import settings_service

        settings_service.save(self.db, {"password_login": settings.password_login,
                                        SWITCH_FACTOR_REQUIRED: settings.factor_required,
                                        SWITCH_PASSKEYS: settings.passkeys_allowed}, commit=False)

    def active_providers(self) -> int:
        from ..models import OidcProvider

        return int(self.db.scalar(select(func.count()).select_from(OidcProvider)
                                  .where(OidcProvider.enabled.is_(True))) or 0)

    def commit(self) -> None:
        self.db.commit()

    def rollback(self) -> None:
        self.db.rollback()


def store_of(db: Session) -> KontenStore:
    return KontenStore(db)


@contextmanager
def own_store() -> Iterator[KontenStore]:
    """A store with a session of its own, for work after the answer (a forgotten password, a provider's picture)."""
    from ..db import SessionLocal

    with SessionLocal() as db:
        yield KontenStore(db)


def provider_picture(account_id: int, address: str, issuer: str) -> None:
    """The provider's picture for an account without one, in a thread of its own (a fetch takes up to five seconds).
    Whatever fails, the account stays without a picture; the sign-in went through long before."""

    def work() -> None:
        with own_store() as store:
            nexkonten.pictures.take_provider_picture(store, account_id, address, issuer)

    if PICTURE_IN_THREAD:
        threading.Thread(target=work, name="nexdiary-provider-picture", daemon=True).start()
    else:
        work()
