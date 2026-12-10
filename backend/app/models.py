"""The data model.

Everything lives in SQLite. The schema carries a version number (``db.SCHEMA_VERSION``); a change to a table here
comes with a migration step in ``db.MIGRATIONS`` and a new recorded schema in ``tests/schema/``.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from typing import Any, ClassVar

from sqlalchemy import (
    DDL,
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    and_,
    event,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


def utcnow() -> datetime:
    return datetime.now(UTC)


class UtcDateTime(TypeDecorator[datetime]):
    """SQLite forgets the time zone. Stored as UTC, read back as UTC with the zone attached."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        return None if value is None else value.replace(tzinfo=UTC)


class Base(DeclarativeBase):
    pass


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, nullable=True)


OPERATOR = "operator"
MEMBER = "member"
ROLES = (OPERATOR, MEMBER)

SIGN_IN_PASSWORD = "password"
SIGN_IN_OIDC = "oidc"


class Account(Base):
    """A person. The first account is the operator; the others come by invitation or through OIDC.

    The operator manages accounts and never sees what is written in them."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: Lower case, the name people sign in with. What people see is the display name, when there is one.
    name: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(80), default="")
    #: The version whose "What's new" the account has read or put away.
    whats_new_seen: Mapped[str] = mapped_column(String(32), default="")
    role: Mapped[str] = mapped_column(String(16), default=MEMBER)
    sign_in: Mapped[str] = mapped_column(String(16), default=SIGN_IN_PASSWORD)
    #: Argon2id. Empty for accounts that sign in through OIDC only.
    password_hash: Mapped[str] = mapped_column(String(255), default="")
    email: Mapped[str] = mapped_column(String(255), default="")
    #: Before the sign-in provider list: the subject of the one provider of the settings. It became a link of the
    #: entry ``oidc`` (``oidc_links``) and stays for one version as the way back to 0.6, written from the links
    #: (``services/oidc_store.mirror_way_back``); nothing reads it to find anybody.
    oidc_subject: Mapped[str] = mapped_column(String(255), default="")
    #: The interface language; empty: the browser's.
    language: Mapped[str] = mapped_column(String(16), default="")
    #: What the person chose for themselves (``routers/auth.py``, ``PROFILE``): only what it chose is kept.
    profile: Mapped[Any] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: Set when the operator blocked the account: no sign-in, sessions and tokens end at once.
    blocked_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: The second factor (``services/totp.py``): the seed encrypted with the server secret, empty while off; the
    #: recovery codes as a JSON list of keyed hashes; the time step of the last code taken (no replay).
    totp_secret_enc: Mapped[str] = mapped_column(Text, default="")
    totp_recovery: Mapped[str] = mapped_column(Text, default="")
    totp_last_step: Mapped[int] = mapped_column(Integer, default=0)
    #: The profile picture (``services/avatars.py``): a square WebP drawn anew, loaded only when asked for.
    avatar: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    avatar_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: Whether the values the app starts with were laid out for this person (``services/diary.py``). Set once, so
    #: that values a person deleted do not come back.
    values_seeded: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    #: Whether the account ever signed in: its very first sign-in is no "new device" (``services/notices.py``).
    signed_in_before: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    #: The user handle its passkeys carry (``services/passkeys.py``): random, the same for all of its passkeys, so a
    #: passkey names its account without its name or id. Hex; empty until the first passkey.
    passkey_handle: Mapped[str] = mapped_column(String(64), default="", server_default=text("''"))
    #: What the operator allows this person (on from the start; the operator takes single accounts out): the AI
    #: (``services/ai.py``) and a connection to Immich (``services/immich.py``). Both come on top of the operator's
    #: switch for the whole server and, for the AI, the person's own switch.
    ai_allowed: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    immich_allowed: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    #: The notes written after midnight (``services/diary.py``, ``night_of``): the date of the night the person
    #: answered for (the calendar day the hours between 0:00 and 3:59 belong to) and the day they said its notes
    #: belong to. Only read while that night lasts.
    night_for: Mapped[str | None] = mapped_column(String(10), nullable=True)
    night_day: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # --- Since the shared account module (``vendor/nexkonten``, ``services/konten_store.py``) ---------------------
    # Added on top of 0.12.0 without a new schema version (``db.ADDITIONS``): 0.12.0 still opens the database and
    # leaves these columns alone (each has a default for the rows it writes).
    #: The address **counts**: signing in with it, "Forgot your password?", notices. Every address of 0.12.0 counts.
    email_confirmed: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    #: The address was **proven** by a link sent there (nexdiary knew no such link before: 0 for the Bestand).
    email_proven: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    #: ``provider`` for an address that follows a sign-in provider, "" for an own one.
    email_source: Mapped[str] = mapped_column(String(16), default="", server_default=text("''"))
    #: The address a provider knows an account with a password by, only offered ("Use the address from <provider>?");
    #: the provider's name as on its button; the address the person said "No, thanks" to, for good.
    offered_email: Mapped[str] = mapped_column(String(255), default="", server_default=text("''"))
    offered_email_provider: Mapped[str] = mapped_column(String(80), default="", server_default=text("''"))
    declined_email: Mapped[str] = mapped_column(String(255), default="", server_default=text("''"))
    #: "" for a picture the person set (and every picture of 0.12.0), ``provider`` for one taken from a provider.
    avatar_source: Mapped[str] = mapped_column(String(16), default="", server_default=text("''"))
    #: What the marks of known browsers are signed with: random per account, new with a new password, a block, a
    #: deletion. Filled at the start for accounts of 0.12.0 (``db._additions_accounts``).
    device_key: Mapped[str] = mapped_column(String(64), default="", server_default=text("''"))
    #: An authenticator being set up: its seed sealed in a context of its own, waiting ten minutes for its first code.
    totp_pending: Mapped[str] = mapped_column(Text, default="", server_default=text("''"))
    totp_pending_until: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: The password was set through a link: where it came from (``self``, ``operator``, ``server``); the account page
    #: lists the ways in that stayed ("These devices still have access") until put away.
    new_password_origin: Mapped[str] = mapped_column(String(16), default="", server_default=text("''"))
    #: The password was set through the operator's link or the emergency command: the page says so once.
    password_reset_notice: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    #: When the password was last set ("Last changed" under Security); None for passwords of 0.12.0.
    password_changed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: Deleted by the operator (the shared account module 1.1.0): gone for everybody and kept 30 days to bring back,
    #: then purged for good (``services/konten_store.purge_account``). None: not deleted.
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: What this account may keep, in bytes (``services/quota.py``); None: no limit. Accounts of 0.12.0 and new
    #: accounts get the server's "GB per person" of before (``storage_per_person_gb``) as their own (plan E24).
    storage_limit: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    #: The language of the browser the account was last seen with (konten 1.2.0: setup, invitation, every sign-in,
    #: ``nexkonten.profiles.note_browser_language``), "" while none is known. A mail to an account that chose no
    #: language of its own speaks it (``services/kontenpost.language_for``). Accounts of before start with "".
    browser_language: Mapped[str] = mapped_column(String(16), default="", server_default=text("''"))

    @classmethod
    def in_use(cls) -> Any:
        """The SQL condition of ``not out``: neither blocked nor deleted."""
        return and_(cls.blocked_at.is_(None), cls.deleted_at.is_(None))

    @property
    def out(self) -> bool:
        """Blocked or deleted: no way in, not offered to anybody (sharing, capsules, the family question)."""
        return self.blocked_at is not None or self.deleted_at is not None
    #: Not stored. True on the account of a session that came through a provider which checks the second factor
    #: itself (``AuthSession.provider_checked``): "Require a second factor" does not send that session to set one up.
    provider_checked: ClassVar[bool] = False


#: What a session may do (``deps.require_account``): everything; only set up the second factor right after signing in;
#: only confirm that the recovery codes are kept. The last two never become ``full`` themselves: a new session does.
STAGE_FULL = "full"
STAGE_SETUP = "setup"
STAGE_CODES = "codes"


def _session_uid() -> str:
    return secrets.token_hex(16)


class AuthSession(Base):
    """A browser session. Only the hash of the token is stored; the token itself lives in the cookie.

    ``uid`` names the session in the list of signed-in devices (never the token or its hash). ``remember``: the
    person ticked "stay signed in on this device", the session lasts until it was not used for ``session_days``;
    without, it ends with the browser and after twelve hours at the latest."""

    __tablename__ = "auth_sessions"
    __table_args__ = (Index("uq_auth_sessions_uid", "uid", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(255), default="")
    uid: Mapped[str] = mapped_column(String(32), default=_session_uid, server_default=text("''"))
    remember: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    stage: Mapped[str] = mapped_column(String(8), default=STAGE_FULL, server_default=text("'full'"))
    #: This sign-in came through a provider whose entry says "The provider checks the second factor itself": the
    #: operator's "Require a second factor" does not send it to set one up, whatever the account is. The same account
    #: signing in with its password is asked as before. ``server_default``: 0.6 writes sessions without it.
    provider_checked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    #: ``browser`` (every session nexdiary starts); ``device`` the shared account module knows for a paired device,
    #: which nexdiary has none of. Added on top of 0.12.0 (``db.ADDITIONS``).
    kind: Mapped[str] = mapped_column(String(8), default="browser", server_default=text("'browser'"))


class OidcProvider(Base):
    """A sign-in provider (OpenID Connect), one row each, the columns the shared module expects. Read
    and written only through ``services/oidc_store.py`` for the shared module ``vendor/nexoidc``. Nothing a person
    writes in the diary is here: operational data, like the settings."""

    __tablename__ = "oidc_providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: Part of the callback address ``/api/oidc/<slug>/callback``; fixed once made.
    slug: Mapped[str] = mapped_column(String(40), unique=True)
    #: The name on the sign-in button.
    label: Mapped[str] = mapped_column(String(64))
    #: Stored without blanks and without a slash at the end.
    issuer: Mapped[str] = mapped_column(String(500))
    client_id: Mapped[str] = mapped_column(String(255))
    #: Encrypted with the server secret under the context ``oidc-provider:<id>``; empty for a public client.
    client_secret_enc: Mapped[str] = mapped_column(Text, default="", server_default=text("''"))
    scopes: Mapped[str] = mapped_column(String(500), default="openid profile email",
                                        server_default=text("'openid profile email'"))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    #: "New people get an account": off from the start.
    auto_create: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    #: "The provider checks the second factor itself": on from the start for a new entry; the entry the old settings
    #: became keeps what nexdiary did before (``oidc_second_factor_by_provider``).
    trusts_second_factor: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    #: "" by hand, "authentik" made by the authentik button.
    managed: Mapped[str] = mapped_column(String(20), default="", server_default=text("''"))
    position: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    #: A callback path the provider knew before (only a migration sets it); "" is the standard one.
    redirect_path: Mapped[str] = mapped_column(String(300), default="", server_default=text("''"))
    #: The redirect address the authentik button registered at authentik the last time ("" for none).
    registered_redirect: Mapped[str] = mapped_column(String(500), default="", server_default=text("''"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class OidcLink(Base):
    """One identity at one provider, bound to one account. Found only by ``(provider_id, subject)``, never by an
    address: ``email`` is for display. It opens nothing of a diary by itself: a sign-in through it is a session of
    this account, and the account's data key lies in ``user_keys``, wrapped with the master key."""

    __tablename__ = "oidc_links"
    __table_args__ = (
        UniqueConstraint("provider_id", "subject", name="uq_oidc_links_provider_subject"),
        UniqueConstraint("provider_id", "account_id", name="uq_oidc_links_provider_account"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("oidc_providers.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(255))
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    #: The ``iss`` of the token that made the link (with Entra ``common`` the real tenant).
    issuer: Mapped[str] = mapped_column(String(500))
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class Passkey(Base):
    """A passkey of an account (WebAuthn, ``services/passkeys.py``): signs in without password and code, and counts
    as a second factor. Only the public key is kept; ``sign_count`` is the authenticator's counter as last seen."""

    __tablename__ = "passkeys"
    __table_args__ = (
        Index("uq_passkeys_uid", "uid", unique=True),
        Index("uq_passkeys_credential", "credential_id", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    credential_id: Mapped[bytes] = mapped_column(LargeBinary)
    public_key: Mapped[bytes] = mapped_column(LargeBinary)
    sign_count: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class Invite(Base):
    """A link that brings somebody in with a new account. Only the hash of the token is stored; used once, then gone."""

    __tablename__ = "invites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    email: Mapped[str] = mapped_column(String(255), default="")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    #: What the operator gave as the display name (the form shows it); invitations of 0.12.0 have none.
    display_name: Mapped[str] = mapped_column(String(80), default="", server_default=text("''"))
    #: The link went by mail to ``email``: whoever comes through it with that address proved it.
    mailed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))


class PasswordReset(Base):
    """A link with which a person sets a new password (``services/resets.py``). Only the hash of the token is stored;
    used once, then gone. At most one per account: a new one replaces the one before."""

    __tablename__ = "password_resets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    #: The operator who sent it; empty when the person asked for it themselves ("Forgot your password?").
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    #: ``self`` ("Forgot your password?"), ``operator`` (under Accounts) or ``server`` (the emergency command). Links
    #: of 0.12.0: ``operator`` where an operator made them, else ``self``.
    origin: Mapped[str] = mapped_column(String(16), default="self", server_default=text("'self'"))


class FormerName(Base):
    """A username an account had before, or the name of an account deleted for good (``account_id`` None): nobody
    else takes it, ever (the draft: old usernames are reserved for good)."""

    __tablename__ = "former_names"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
                                                   index=True)
    name: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class EmailChange(Base):
    """A new address waiting for the link sent there (``/email/<token>``); only the hash of the token is kept. One
    per account: a new one replaces the one before."""

    __tablename__ = "email_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    address: Mapped[str] = mapped_column(String(255))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)


class SetupClaim(Base):
    """The setup, once per database: one row with id 1; a second setup fails at the primary key, also from another
    process."""

    __tablename__ = "setup_claims"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class FailedUnknown(Base):
    """Wrong sign-ins that named no account, one counter row: written as costly as a failure at an account, so that
    the time of an answer tells nobody which names exist."""

    __tablename__ = "failed_unknown"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


class MailOutbox(Base):
    """System mail waiting to go out (``vendor/nexpost``, ``services/post_store.py``): the letter as JSON, tries and
    the next one, the last error. What went out or was given up stays a while for the operator's page."""

    __tablename__ = "mail_outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    letter: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    next_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    sent_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    error: Mapped[str] = mapped_column(String(500), default="")
    #: A letter of the app sent only once (post 1.1.0, ``Letter.key``); None for every other letter.
    key: Mapped[str | None] = mapped_column(String(120), nullable=True, default=None)

    __table_args__ = (Index("ix_mail_outbox_key", "key", unique=True),)


class ApiToken(Base):
    """A token an account made for programs (``/api/v1``). Only the SHA-256 is stored.

    The name is sealed with the owner's data key (``name_enc``); ``name`` stays empty. A token made before that, whose
    name still stands in the clear, is sealed at the next start (``services/apitokens.py``)."""

    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100), default="")
    #: ``read``, the only level there is.
    level: Mapped[str] = mapped_column(String(8))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prefix: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    blocked_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    name_enc: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)


# --- AI tools (MCP) --------------------------------------------------------------------------------------------------
#
# The shared module mcp (``vendor/nexmcp``) over tables of nexdiary's own, made as additions (``db.ADDITIONS``) so that
# 0.12.0 still starts on the database. MCP keys made by hand and the keys of programs that connected by OAuth live in
# ``mcp_keys``, never in ``api_tokens``: an older version reads every row there as an API token. Only SHA-256 of codes
# and tokens is stored; what a person wrote (a key's name, a request's arguments and its answer) is sealed with the
# person's data key like everything else.


class McpKey(Base):
    """An MCP key made by hand (``client_id`` empty) or the key of a program (OAuth). ``name_enc`` holds the name a
    person gave a key, sealed; a program's ``name`` is the name it registered with."""

    __tablename__ = "mcp_keys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    name_enc: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    #: ``read`` or ``write``.
    level: Mapped[str] = mapped_column(String(8))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prefix: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    blocked_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: The extras that are on, as JSON (``{"entries": true}``: "Einträge lesen").
    extras: Mapped[str] = mapped_column(Text, default="{}")
    client_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    refresh_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    signed_in_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    refreshed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class McpClient(Base):
    """A program that registered itself (RFC 7591)."""

    __tablename__ = "mcp_clients"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    #: Its return addresses, as JSON.
    redirect_uris: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class McpCode(Base):
    """A code an account gave a program on the consent page: traded once, within ten minutes."""

    __tablename__ = "mcp_codes"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(64))
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    redirect_uri: Mapped[str] = mapped_column(Text)
    challenge: Mapped[str] = mapped_column(String(128))
    level: Mapped[str] = mapped_column(String(8))
    extras: Mapped[str] = mapped_column(Text, default="{}")
    resource: Mapped[str] = mapped_column(Text, default="")
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)


class McpSpent(Base):
    """Codes and refresh tokens already traded: brought again, they end their program."""

    __tablename__ = "mcp_spent"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    key_id: Mapped[int] = mapped_column(Integer, index=True)
    spent_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class McpToolRight(Base):
    """A key's own right for one tool, only where it differs from the default (allow, ask, deny)."""

    __tablename__ = "mcp_tool_rights"

    key_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tool: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(8))


class McpRequest(Base):
    """A call of a tool set to "ask", waiting for the account. ``body_enc`` (the key's name, the arguments, their sum,
    the line for the list) and ``result_enc`` are sealed with the account's data key."""

    __tablename__ = "mcp_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    key_id: Mapped[int] = mapped_column(Integer, index=True)
    tool: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    decided_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    decided_by: Mapped[str] = mapped_column(String(200), default="")
    dangerous: Mapped[bool] = mapped_column(Boolean, default=False)
    body_enc: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    result_enc: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)


class AiEvent(Base):
    """One line of "what went out" to the AI (the shared module ki, K5): a task a person started by a button keeps
    its text sealed with the person's data key (``sent``), an automatic one only the line. 14 days, at most 200 per
    account."""

    __tablename__ = "ai_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    task: Mapped[str] = mapped_column(String(40))
    to: Mapped[str] = mapped_column(String(255), default="")
    model: Mapped[str] = mapped_column(String(200), default="")
    manual: Mapped[bool] = mapped_column(Boolean, default=True)
    chars: Mapped[int] = mapped_column(Integer, default=0)
    outcome: Mapped[str] = mapped_column(String(40), default="")
    sent: Mapped[str] = mapped_column(Text, default="")


class AiOwnAccess(Base):
    """An account's own AI service, where the operator lets each account set up its own (the shared module ki, way
    "own", K2): the same fields as the operator's; the key sealed with the server's secret for this account."""

    __tablename__ = "ai_own_access"

    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    api: Mapped[str] = mapped_column(String(16))
    url: Mapped[str] = mapped_column(String(255), default="")
    model: Mapped[str] = mapped_column(String(200), default="")
    key_enc: Mapped[str] = mapped_column(Text, default="")


# --- The diary -------------------------------------------------------------------------------------------------------
#
# What a person writes is sealed with their own data key (``services/vault.py``): AES-256-GCM per field, bound to the
# person, the table, the column and the row. In the clear stays only what sorting needs: dates, times, positions.


class UserKey(Base):
    """A person's data key, wrapped with the master key. Deleting it makes everything the person wrote unreadable."""

    __tablename__ = "user_keys"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Day(Base):
    """The page of one day: title, text, tags, values and how it came about, sealed in one field."""

    __tablename__ = "days"
    __table_args__ = (UniqueConstraint("user_id", "date", name="uq_days_user_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    #: ``YYYY-MM-DD`` in the person's own time zone.
    date: Mapped[str] = mapped_column(String(10))
    content_enc: Mapped[bytes] = mapped_column(LargeBinary)
    #: Counts every change: a change is written only onto the revision it was read from (no lost update).
    revision: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    #: When the person locked the day for good: set once, never cleared. A locked day cannot be changed or deleted, nor
    #: can its notes or photos (``services/diary.py``); only deleting the account takes it away. A trigger holds the
    #: row still, whatever code runs.
    locked_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


#: The row of a locked day is never updated again (not its text, not the mark itself): the database says no, whatever
#: asks. Deleting stays possible for the cascade of a deleted account; the application refuses it for the person.
event.listen(
    Day.__table__,
    "after_create",
    DDL(
        "CREATE TRIGGER trg_days_locked_stays BEFORE UPDATE ON days WHEN OLD.locked_at IS NOT NULL "
        "BEGIN SELECT RAISE(ABORT, 'day is locked'); END"
    ),
)


class Note(Base):
    """A note thrown down during the day. ``uid`` comes from the browser, so sending the same note twice keeps one."""

    __tablename__ = "notes"
    __table_args__ = (
        UniqueConstraint("user_id", "uid", name="uq_notes_user_uid"),
        Index("ix_notes_user_date", "user_id", "date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str] = mapped_column(String(36))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    date: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    text_enc: Mapped[bytes] = mapped_column(LargeBinary)
    #: The question a note answers (writing prompts), as it was shown.
    prompt_enc: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    #: A photo that came with the note.
    photo_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    #: Which question that was (``schoen.0``, ``own.<hex>``), sealed too: "answered today" holds in every language.
    prompt_ref_enc: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    #: The feeling the person named for the note (``services/feelings.py``, its id), sealed. An addition, not a step.
    feeling_enc: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)


class ValueDef(Base):
    """One of the things a person rates from 1 to 10 each day. Its name says something about the person: sealed."""

    __tablename__ = "value_defs"
    __table_args__ = (UniqueConstraint("user_id", "uid", name="uq_value_defs_user_uid"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    #: Name, the words for 1 and for 10, a hint, whether it is asked.
    data_enc: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Photo(Base):
    """A photo of a day. The picture itself lies sealed in the media folder (``services/photos.py``): the original,
    drawn anew without anything but its pixels, and a smaller copy for lists. Its file names are the random ``uid``
    (and ``uid.p``); what the database keeps in the clear is what sorting and laying out need."""

    __tablename__ = "photos"
    __table_args__ = (
        UniqueConstraint("uid", name="uq_photos_uid"),
        UniqueConstraint("user_id", "upload_id", name="uq_photos_user_upload"),
        Index("ix_photos_user_date", "user_id", "date"),
        #: The same photo of Immich taken over twice (a double tap, two tabs) stays one photo.
        Index("uq_photos_user_asset", "user_id", "asset_id", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    date: Mapped[str] = mapped_column(String(10))
    #: ``upload`` or ``immich``.
    source: Mapped[str] = mapped_column(String(8), default="upload")
    #: Which photo of Immich it was copied from, and for what (the day or a note): a keyed hash of the person
    #: (``services/immich.py``), never the asset's own id.
    asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: Made by the browser for one upload: the same upload sent twice keeps one photo.
    upload_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    #: Bytes on disk, sealed: the original and the smaller copy.
    size: Mapped[int] = mapped_column(Integer)
    preview_size: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    #: Taken for a note (a raw note of the day), not for the page: it goes with the notes, never with the photos of
    #: the day, whether or not a note still holds it. Set once, never taken back.
    on_note: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    #: Taken for a picture in the text of the page (the picture button of the editor): such a photo goes when the page
    #: is saved or its draft thrown away and nothing holds it any more (``diary.tidy_text_photos``). Chosen again on
    #: purpose (a photo of the day, a cover), it stays for good.
    for_text: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))


class Draft(Base):
    """What is being written on a day and not saved yet, sealed like the day: kept while typing, so that a closed tab,
    an empty battery or a lost connection loses nothing. ``base_revision`` is the revision of the day the writing
    started from (-1: there was no page), so that saving it later does not silently overwrite a newer page."""

    __tablename__ = "drafts"
    __table_args__ = (UniqueConstraint("user_id", "date", name="uq_drafts_user_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    date: Mapped[str] = mapped_column(String(10))
    content_enc: Mapped[bytes] = mapped_column(LargeBinary)
    base_revision: Mapped[int] = mapped_column(Integer, default=-1)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    #: Made by the automatic writing in the morning and not touched since: it waits for the person and counts as no
    #: page. Saving the draft from the writing view makes it the person's own (0).
    auto: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))


class WritingPrompts(Base):
    """The writing prompts a person chose, sealed like the diary: whether questions are shown, which groups, the own
    questions (they say something about the person), and how often "another question" was asked on which day. One row
    per person; a change is written only onto the revision it was read from."""

    __tablename__ = "writing_prompts"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    content_enc: Mapped[bytes] = mapped_column(LargeBinary)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class WritingTemplates(Base):
    """The templates a person made for their pages, sealed like the diary: names and headings say something about the
    person. One row per person with every template and the choice of the default; a change is written only onto the
    revision it was read from."""

    __tablename__ = "writing_templates"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    content_enc: Mapped[bytes] = mapped_column(LargeBinary)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class ImmichLink(Base):
    """A person's own Immich: its address, the API key and the choices of the card, sealed in one field with the
    person's data key. Only the person's own requests use it; the operator sees how many there are, never one."""

    __tablename__ = "immich_links"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    content_enc: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


# --- Web Push and reminders ----------------------------------------------------------------------------------------


class PushDevice(Base):
    """A browser or an app on the home screen that gets reminders (``services/push.py``). What the browser handed
    over (the address at its push service and the two keys) and the name of the device are sealed with the person's
    data key: the address is a key in itself, whoever has it may send to the device. ``endpoint_key`` is a keyed
    hash of the address, so that the same browser signing up twice stays one device."""

    __tablename__ = "push_devices"
    __table_args__ = (
        UniqueConstraint("uid", name="uq_push_devices_uid"),
        UniqueConstraint("user_id", "endpoint_key", name="uq_push_devices_user_endpoint"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    endpoint_key: Mapped[str] = mapped_column(String(64))
    content_enc: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    #: The last message the push service took for this device.
    last_used_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class ReminderMark(Base):
    """The day the last reminder went out for, in the person's own time zone. Set before sending, and only where it
    stood earlier (a conditional update): two server processes, two rounds in the same minute or a restart send one
    reminder, never two."""

    __tablename__ = "reminder_marks"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    #: ``YYYY-MM-DD``; empty while none went out.
    sent_for: Mapped[str] = mapped_column(String(10), default="")


class AutoMark(Base):
    """The day the automatic writing last tried for, in the person's own time zone: set before the AI is asked, and
    only where it stood earlier (a conditional update), so that each day is tried once, whatever comes of it."""

    __tablename__ = "auto_marks"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    #: ``YYYY-MM-DD``; empty while none was tried.
    tried_for: Mapped[str] = mapped_column(String(10), default="")


# --- Sharing ---------------------------------------------------------------------------------------------------------
#
# A share lets one other person read one day of the owner. Nothing is copied: whoever reads a shared day gets it opened
# from the owner's own sealed page at that moment (``services/sharing.py``), and only the parts the share allows.


class Share(Base):
    """One day of ``owner_id``, shown to ``to_user_id``. Bound to the day itself: deleting the page deletes its shares,
    deleting either account too. Read only for the person it is shared with; they cannot pass it on."""

    __tablename__ = "shares"
    __table_args__ = (
        UniqueConstraint("owner_id", "day_date", "to_user_id", name="uq_shares_owner_day_to"),
        ForeignKeyConstraint(["owner_id", "day_date"], ["days.user_id", "days.date"], ondelete="CASCADE"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    day_date: Mapped[str] = mapped_column(String(10))
    to_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    #: The ratings of the day go with it.
    with_values: Mapped[bool] = mapped_column(Boolean, default=False)
    #: The raw notes of the day go with it, and the photos that came with them.
    with_notes: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Heart(Base):
    """The one sign a person can send back for a day shared with them; at most one per share."""

    __tablename__ = "hearts"

    share_id: Mapped[int] = mapped_column(ForeignKey("shares.id", ondelete="CASCADE"), primary_key=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class ShareSeen(Base):
    """When the person a day is shared with first opened it: until then it counts as new."""

    __tablename__ = "share_seen"

    share_id: Mapped[int] = mapped_column(ForeignKey("shares.id", ondelete="CASCADE"), primary_key=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


# --- Time capsules ---------------------------------------------------------------------------------------------------
#
# A letter that opens on a date, to oneself or to others on the server (``services/capsules.py``). Its title, text and
# photo are sealed with a key of the capsule's own; that key is sealed once for every person who holds the capsule,
# with that person's data key. So the capsule outlives the account that wrote it, and a person who goes takes only
# their own copy of the key.


class Capsule(Base):
    """One time capsule. In the clear only what sorting, opening and the rules need: who sent it, the day it opens, the
    day it was written, whether it is sealed for its sender; its photos lie in ``capsule_photos``."""

    __tablename__ = "capsules"
    __table_args__ = (
        UniqueConstraint("uid", name="uq_capsules_uid"),
        #: Made by the browser for one capsule: "Verschließen" sent twice keeps one capsule.
        UniqueConstraint("sender_id", "client_id", name="uq_capsules_sender_client"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str] = mapped_column(String(32))
    #: Empty once the account that wrote it is deleted: the capsule stays with the people it was for.
    sender_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
                                                  index=True)
    client_id: Mapped[str] = mapped_column(String(36))
    #: A keyed hash (with the sender's data key) of what the browser asked to close, to answer the same request sent
    #: again without opening the capsule: never its words in the clear.
    request_mac: Mapped[str] = mapped_column(String(64))
    #: ``YYYY-MM-DD``: from 00:00 of this day in each recipient's own time zone the capsule is open for them.
    opens_on: Mapped[str] = mapped_column(String(10))
    #: ``YYYY-MM-DD`` in the sender's time zone, the day it was first closed.
    written_on: Mapped[str] = mapped_column(String(10))
    #: Only for the sender: until the day nobody can read or change it, the sender neither.
    sealed: Mapped[bool] = mapped_column(Boolean, default=False)
    title_enc: Mapped[bytes] = mapped_column(LargeBinary)
    text_enc: Mapped[bytes] = mapped_column(LargeBinary)
    #: Counts every change: a change is written only onto the revision it was read from.
    revision: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    #: The first moment the server saw it open for one of its recipients: from then on it cannot be changed or taken
    #: back. Set in the same statement order as a change, so the two never pass each other.
    first_opened_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: The text is plain words, written before letters were Markdown (schema 15 and older): read, it is given out
    #: escaped, so that a "*" or a "# " in it stays a character. The first change writes Markdown and clears it.
    plain: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))


class CapsulePhoto(Base):
    """One photo of a capsule, in the media folder (``uid`` and ``uid.p``), sealed with the capsule's key and bound to
    the capsule, the photo, the day it opens and its seal. As many as the sender's storage holds; in the order they
    were added."""

    __tablename__ = "capsule_photos"
    __table_args__ = (UniqueConstraint("capsule_id", "position", name="uq_capsule_photos_capsule_position"),)

    uid: Mapped[str] = mapped_column(String(32), primary_key=True)
    capsule_id: Mapped[int] = mapped_column(ForeignKey("capsules.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    #: Bytes of both files on disk; counted in the sender's storage.
    size: Mapped[int] = mapped_column(Integer)


class CapsuleKey(Base):
    """The key of one capsule, sealed with the data key of one person who holds it: each recipient, and the sender
    (who may be a recipient too). Deleting the account deletes this copy only."""

    __tablename__ = "capsule_keys"

    capsule_id: Mapped[int] = mapped_column(ForeignKey("capsules.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    #: The capsule is for this person; false: the sender's own copy of a capsule only for others.
    recipient: Mapped[bool] = mapped_column(Boolean, default=True)
    #: The person's time zone when the capsule came to them (an IANA name; empty: the server's own). Opening and the
    #: push of the day follow it: changing one's zone later opens nothing earlier.
    zone: Mapped[str] = mapped_column(String(64), default="")
    key_enc: Mapped[bytes] = mapped_column(LargeBinary)
    #: The push "a capsule came for you" went out (or is not owed: the sender's own copy).
    arrival_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    #: The push "it has opened" went out on its day.
    open_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    #: When the recipient first read it, once it was open: until then it counts as new.
    read_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class CapsuleUpload(Base):
    """A photo chosen for a capsule that is not closed yet, sealed with the uploader's data key. Taken over (sealed
    anew with the capsule's key) when the capsule is closed or changed; gone after a day when nothing took it."""

    __tablename__ = "capsule_uploads"
    __table_args__ = (UniqueConstraint("user_id", "upload_id", name="uq_capsule_uploads_user_upload"),)

    uid: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    upload_id: Mapped[str] = mapped_column(String(36))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    size: Mapped[int] = mapped_column(Integer)
    preview_size: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


# --- The family question ---------------------------------------------------------------------------------------------


class FamilyAnswer(Base):
    """The answer of one person to the family question of one day (``services/family.py``), sealed with that person's
    data key. In the clear only the day and which question it was: the question follows from the day for everybody."""

    __tablename__ = "family_answers"
    __table_args__ = (UniqueConstraint("user_id", "date", name="uq_family_answers_user_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    #: ``YYYY-MM-DD`` in the answering person's own time zone.
    date: Mapped[str] = mapped_column(String(10))
    question: Mapped[str] = mapped_column(String(16))
    text_enc: Mapped[bytes] = mapped_column(LargeBinary)
    #: The note of the day the answer also became (its id), so that changing the answer changes that note too.
    note_uid: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


# --- Attachments of a day --------------------------------------------------------------------------------------------


class Attachment(Base):
    """A video, a sound, a PDF or a link that belongs to a day (``services/attachments.py``). The file lies sealed in
    pieces in the media folder (``services/sealed_file.py``) under ``file_id``, a still of a video under ``uid.p``; a
    link has no file. Everything that says what it is (its name, the address of a link, length, size in pixels, the
    codec) is sealed in ``meta_enc``; in the clear only what sorting, the limits and the queue of the conversion
    need."""

    __tablename__ = "attachments"
    __table_args__ = (
        UniqueConstraint("uid", name="uq_attachments_uid"),
        UniqueConstraint("user_id", "upload_id", name="uq_attachments_user_upload"),
        Index("ix_attachments_user_date", "user_id", "date"),
        Index("ix_attachments_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    #: ``YYYY-MM-DD`` in the person's own time zone.
    date: Mapped[str] = mapped_column(String(10))
    #: ``video``, ``audio``, ``pdf`` or ``link``.
    kind: Mapped[str] = mapped_column(String(8))
    #: ``ready``, ``queued`` or ``converting`` (turning HEVC into H.264), ``failed`` (that did not work; the file is
    #: the one that came, as before).
    status: Mapped[str] = mapped_column(String(12), default="ready")
    #: The name of the sealed file in the media folder: a new one when a conversion replaces it. None for a link.
    file_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: Bytes on disk, sealed: the file and the still of a video.
    size: Mapped[int] = mapped_column(Integer, default=0)
    preview_size: Mapped[int] = mapped_column(Integer, default=0)
    #: Made by the browser for one upload: the same upload sent twice keeps one attachment.
    upload_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    meta_enc: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    #: When the person asked for the conversion: the queue goes oldest first.
    queued_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


# --- Paired devices (module geraete, an addition on top of schema 18) ----------------------------------------------


class AppDevice(Base):
    """A paired iPhone, iPad or Mac (module geraete, ``services/geraete.py``): its key (``ndd_…``) opens
    ``/api/app/1`` and nothing else. Only the SHA-256 of the whole key is kept, never the key."""

    __tablename__ = "app_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: ``ios``, ``ipados``, ``mac``.
    kind: Mapped[str] = mapped_column(String(16), default="ios")
    #: What ``X-Nex-App`` names: "iPhone 16 Pro", "iOS 26.1", the app's version.
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    system: Mapped[str | None] = mapped_column(String(64), nullable=True)
    app_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: How it came in: ``qr``, ``code``, ``browser``, ``icloud``.
    via: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: Where its notifications go (``PUT /api/app/1/push``): the relay's ticket and the device's public X25519 key,
    #: base64; empty: none.
    push_ticket: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    push_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: The kinds of notification the device understands (JSON list); ``NULL``: it named none.
    push_understands: Mapped[Any] = mapped_column(JSON, nullable=True)
    #: The kinds switched on or off on this device (JSON object); ``NULL``: as they come.
    push_kinds: Mapped[Any] = mapped_column(JSON, nullable=True)


class AppPairing(Base):
    """A pairing started in the browser (QR code and the code to type): ten minutes, one device. Secret and code are
    kept as SHA-256 only."""

    __tablename__ = "app_pairings"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    secret_hash: Mapped[str] = mapped_column(String(64))
    code_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: The device that used it; empty while it waits.
    device_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AppCode(Base):
    """The one-time code the sign-in in the browser (``/app-connect?state=…``) hands to the app: five minutes, once,
    only its SHA-256 kept."""

    __tablename__ = "app_codes"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    state: Mapped[str] = mapped_column(String(200), default="")
    challenge: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class AppGoneSibling(Base):
    """When a disconnected device that came in over iCloud was made: the limit of new devices per hour counts it on
    after it was disconnected (module geraete, G33). Rows older than an hour go at the next disconnect."""

    __tablename__ = "app_gone_siblings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


#: --- What changed, for the app (``/api/app/1/changes``, an addition on top of schema 18) ---------------------------


class AppSeq(Base):
    """The one counter of the server: every change that touches a day or a collection of a person takes the next number
    (``services/app_sync.py``). ``floor``: numbers below it were given out before a restore and are not taken any more
    (``410 cursor_expired``). One row, ``id`` 1."""

    __tablename__ = "app_seq"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    floor: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))


class AppStamp(Base):
    """The last number a day (``key`` its date) or a collection of a person took, written by triggers on every table
    that holds a part of it (``db._APP_SYNC_TRIGGERS``), whatever code writes. A day with nothing left keeps its stamp:
    the app learns that it is gone."""

    __tablename__ = "app_stamps"
    __table_args__ = (Index("ix_app_stamps_user_seq", "user_id", "seq"),)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    #: ``day``, ``values``, ``templates``, ``prompts``, ``account``, ``signal``.
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    #: The date of a day, the name of a signal, empty for a collection.
    key: Mapped[str] = mapped_column(String(16), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer)


#: A locked day takes no attachment and gives none away, whatever code asks; the cascade of a deleted account (its row
#: is gone by then) still takes them.
for _statement in (
    (
        "CREATE TRIGGER trg_attachments_locked_insert BEFORE INSERT ON attachments WHEN EXISTS (SELECT 1 FROM days "
        "WHERE days.user_id = NEW.user_id AND days.date = NEW.date AND days.locked_at IS NOT NULL) "
        "BEGIN SELECT RAISE(ABORT, 'day is locked'); END"
    ),
    (
        "CREATE TRIGGER trg_attachments_locked_delete BEFORE DELETE ON attachments WHEN EXISTS (SELECT 1 FROM days "
        "WHERE days.user_id = OLD.user_id AND days.date = OLD.date AND days.locked_at IS NOT NULL) "
        "AND EXISTS (SELECT 1 FROM users WHERE users.id = OLD.user_id) "
        "BEGIN SELECT RAISE(ABORT, 'day is locked'); END"
    ),
    (
        "CREATE TRIGGER trg_attachments_locked_move BEFORE UPDATE OF user_id, date ON attachments "
        "WHEN (NEW.user_id IS NOT OLD.user_id OR NEW.date IS NOT OLD.date) AND EXISTS (SELECT 1 FROM days "
        "WHERE days.locked_at IS NOT NULL AND ((days.user_id = OLD.user_id AND days.date = OLD.date) "
        "OR (days.user_id = NEW.user_id AND days.date = NEW.date))) "
        "BEGIN SELECT RAISE(ABORT, 'day is locked'); END"
    ),
):
    event.listen(Attachment.__table__, "after_create", DDL(_statement))


__all__ = [
    "MEMBER",
    "OPERATOR",
    "ROLES",
    "SIGN_IN_OIDC",
    "SIGN_IN_PASSWORD",
    "STAGE_CODES",
    "STAGE_FULL",
    "STAGE_SETUP",
    "Account",
    "AiEvent",
    "AiOwnAccess",
    "ApiToken",
    "AppCode",
    "AppDevice",
    "AppGoneSibling",
    "AppPairing",
    "AppSeq",
    "AppStamp",
    "Attachment",
    "AuthSession",
    "Base",
    "Capsule",
    "CapsuleKey",
    "CapsulePhoto",
    "CapsuleUpload",
    "Day",
    "Draft",
    "EmailChange",
    "FailedUnknown",
    "FamilyAnswer",
    "FormerName",
    "Heart",
    "ImmichLink",
    "Invite",
    "MailOutbox",
    "McpClient",
    "McpCode",
    "McpKey",
    "McpRequest",
    "McpSpent",
    "McpToolRight",
    "Note",
    "OidcLink",
    "OidcProvider",
    "Passkey",
    "Photo",
    "PushDevice",
    "ReminderMark",
    "Setting",
    "SetupClaim",
    "Share",
    "ShareSeen",
    "UserKey",
    "ValueDef",
    "WritingPrompts",
    "WritingTemplates",
    "utcnow",
]

# The tables of the shared module verbinden live beside these (registered on the same Base).
from . import models_verbinden  # noqa: E402, F401
