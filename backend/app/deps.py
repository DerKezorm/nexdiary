"""Who is asking.

Every route under ``/api`` except setup, sign-in, invitations, languages and health needs the session cookie.
Changing requests need ``X-Nexdiary-Client`` on top (``GuardMiddleware``): a page on another site can make a browser
send a form with the cookie, but not a request with a header of its own.
"""

from __future__ import annotations

import ipaddress
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import clock
from .config import get_settings
from .db import SessionLocal, get_db
from .errors import detail, error
from .models import OPERATOR, SIGN_IN_PASSWORD, STAGE_CODES, STAGE_FULL, STAGE_SETUP, OidcLink, OidcProvider
from .models import Account as AccountRow
from .security import SESSION_COOKIE, brake, current_session
from .services import accounts, logs, totp
from .vendor import nexwasneu
from .vendor.nexkonten.brake import BRAKE, DOOR_CONFIRM, door_key
from .vendor.nexkonten.common import FRESH_SIGN_IN_MINUTES

DbSession = Annotated[Session, Depends(get_db)]

logger = logging.getLogger("nexdiary.auth")


@lru_cache(maxsize=4)
def _trusted_networks(spec: str) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    networks = []
    for entry in spec.split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            continue
    return tuple(networks)


def parse_address(text: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """The address in a peer or a forwarded hop, without port, brackets or zone; IPv4 in IPv6 dress unwrapped."""
    text = text.strip()
    candidates = [text]
    if text.startswith("[") and "]" in text:
        candidates.insert(0, text[1 : text.index("]")])
    elif text.count(":") == 1:
        candidates.insert(0, text.split(":")[0])
    for candidate in candidates:
        try:
            address = ipaddress.ip_address(candidate.split("%")[0])
        except ValueError:
            continue
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
            return address.ipv4_mapped
        return address
    return None


def normal_address(text: str) -> str:
    """One sender, one spelling, for the brake: IPv6 as its /64 (one connection usually holds a whole /64). Before,
    every port and every way of writing an address counted as a new sender."""
    address = parse_address(text)
    if address is None:
        return text.strip()[:64]
    if isinstance(address, ipaddress.IPv6Address) and not address.is_loopback:
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


def _is_trusted_proxy(text: str) -> bool:
    networks = _trusted_networks(get_settings().trusted_proxies)
    address = parse_address(text) if networks else None
    return address is not None and any(address in network for network in networks)


def is_trusted_proxy(text: str) -> bool:
    """The address belongs to a reverse proxy configured in ``NEXDIARY_TRUSTED_PROXIES``."""
    return _is_trusted_proxy(text)


_warned_unknown_proxy = False


def behind_unknown_proxy(request: Request) -> bool:
    """A request that came through a proxy nexdiary was not told to believe: all senders look alike then."""
    global _warned_unknown_proxy
    if not request.headers.get("x-forwarded-for") or _trusted_networks(get_settings().trusted_proxies):
        return False
    if not _warned_unknown_proxy:
        _warned_unknown_proxy = True
        logger.warning("Requests arrive with X-Forwarded-For, but NEXDIARY_TRUSTED_PROXIES is not set: every sender "
                       "looks like the proxy. Set it to the proxy's address so the sign-in brake can tell them apart.")
    return True


def client_ip(request: Request) -> str:
    """The sender's address, for the brake. ``X-Forwarded-For`` counts only from a configured trusted proxy, and
    then its rightmost hop that is not itself a trusted proxy: everything left of it the sender wrote itself."""
    peer = request.client.host if request.client else "-"
    forwarded = request.headers.get("x-forwarded-for", "")
    if not forwarded or not _is_trusted_proxy(peer):
        return normal_address(peer)
    hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
    for hop in reversed(hops):
        if not _is_trusted_proxy(hop):
            return normal_address(hop)
    return normal_address(hops[0] if hops else peer)


#: What a session that must still set up the second factor may reach: itself, the way out, and the setup (a code
#: from an app or a passkey). Nothing else, checked here for every route there is and every route still to come.
SETUP_ONLY_PATHS = frozenset({
    "/api/auth/me", "/api/auth/logout", "/api/auth/totp/begin", "/api/auth/totp/setup", "/api/auth/totp/confirm",
    "/api/auth/passkeys", "/api/auth/passkeys/begin",
})
#: What a session may reach between setting up the second factor and confirming the recovery codes are kept.
CODES_ONLY_PATHS = frozenset({"/api/auth/me", "/api/auth/logout", "/api/auth/setup/done", "/api/auth/setup/codes"})
#: An account that owes the second factor the operator requires (it was switched on after this session began) still
#: makes, lists and revokes its keys (the key module's rule): they rest until the factor is there (``factor_missing``).
KEY_PATHS = ("/api/connections/keys", "/api/api-tokens")


def _key_path(path: str) -> bool:
    return any(path == start or path.startswith(start + "/") for start in KEY_PATHS)
#: How long after a sign-in through the provider an account without a password may confirm an act with that sign-in
#: (the shared account module: five minutes).
FRESH_MINUTES = FRESH_SIGN_IN_MINUTES


@dataclass(frozen=True)
class SessionInfo:
    """What a route may want to know about the session that asks (``request.state.session``)."""

    uid: str
    stage: str
    remember: bool
    created_at: datetime


def require_account(request: Request) -> AccountRow:
    """The signed-in account, detached from the database session (routes open their own).

    A session right after the password of an account without a second factor (stage ``setup``), one that has just set
    it up and not yet confirmed its recovery codes (``codes``), and a full one of an account that must set one up
    since the operator asks for it, reach only their few paths. A ``setup`` session whose account got a second factor
    elsewhere meanwhile is over: whoever holds it knows the password at most."""
    with SessionLocal() as db:
        found = current_session(db, request.cookies.get(SESSION_COOKIE), client_ip(request))
        if found is None:
            raise error("sign_in_required", "Sign in first.", 401)
        session, account = found
        path = request.url.path
        if session.stage == STAGE_SETUP:
            if totp.has_second_factor(db, account):
                raise error("sign_in_required", "Sign in first.", 401)
            if path not in SETUP_ONLY_PATHS:
                raise error("second_factor_setup_required", "Set up your second factor first.", 403)
        elif session.stage == STAGE_CODES:
            if path not in CODES_ONLY_PATHS:
                raise error("second_factor_setup_required", "Set up your second factor first.", 403)
        elif session.stage != STAGE_FULL:
            raise error("sign_in_required", "Sign in first.", 401)
        elif path not in SETUP_ONLY_PATHS and not _key_path(path) and totp.setup_required(db, account):
            raise error("second_factor_setup_required", "Set up your second factor first.", 403)
        request.state.session = SessionInfo(session.uid, session.stage, session.remember, session.created_at)
        db.expunge(account)
    logs.set_actor(account.name)
    return account


def session_of(request: Request) -> SessionInfo:
    """The session of a route behind ``Account`` (``require_account`` put it there)."""
    return request.state.session  # type: ignore[no-any-return]


def require_operator(request: Request, account: Annotated[AccountRow, Depends(require_account)]) -> AccountRow:
    if account.role != OPERATOR:
        raise error("operator_only", "Only the operator may do this.", 403)
    networks = _trusted_networks(get_settings().operator_networks)
    if networks:
        try:
            sender = ipaddress.ip_address(client_ip(request).split("/")[0])
        except ValueError:
            sender = None
        # An IPv6 sender stands as its /64 here: its network's first address is inside the operator's networks
        # exactly when the /64 is (they are not smaller than /64 in a home network).
        if sender is None or not any(sender in network for network in networks):
            raise error("operator_network", "The operator's settings are open only from the home network.", 403)
    return account


Account = Annotated[AccountRow, Depends(require_account)]
OperatorAccount = Annotated[AccountRow, Depends(require_operator)]


def whats_new_viewer(account: Account, db: DbSession) -> nexwasneu.Viewer:
    """The signed-in account as the shared module "What's new" needs it (``vendor/nexwasneu``): the version it read,
    whether it is an operator (sections for operators), how to store a version it read, and its own language."""

    def mark(version: str) -> None:
        row = db.get(AccountRow, account.id)
        if row is not None:
            row.whats_new_seen = version
            db.commit()

    return nexwasneu.Viewer(seen=account.whats_new_seen or "", operator=account.role == OPERATOR, mark=mark,
                            language=account.language or None)


# --- The password once more, while signed in ------------------------------------------------------------------------
#
# Changing the password or linking the account to a provider asks for the password again, and a wrong answer counts
# the way it does at sign-in: otherwise a stolen cookie would be a place to guess without limit. The count is the
# shared module's (``confirm:<account>``, five free), the same its own doors use: a route of nexdiary's own and one of
# the module never count apart.


def _reauth_keys(account: AccountRow) -> tuple[str, ...]:
    return (door_key(DOOR_CONFIRM, account.id),)


def reauth_guard(request: Request, account: AccountRow) -> None:
    """One password typed to confirm: refused while the account is locked or its count waits; counted as a failure
    until ``reauth_succeeded`` takes it back."""
    if accounts.is_locked(account):
        raise error("account_locked", "Too many failed attempts. Try again later.", 429)
    wait = BRAKE.claim(_reauth_keys(account))
    if wait > 0:
        raise too_many(max(1, int(wait + 0.999)))


def reauth_check(request: Request, account: AccountRow) -> None:
    """Refused while the account is locked or its count waits, without counting (a second look in one request)."""
    if accounts.is_locked(account):
        raise error("account_locked", "Too many failed attempts. Try again later.", 429)
    wait = BRAKE.wait(_reauth_keys(account))
    if wait > 0:
        raise too_many(max(1, int(wait + 0.999)))


def reauth_failed(request: Request, db: Session, account: AccountRow) -> None:
    accounts.note_failure(db, account)


def reauth_succeeded(request: Request, db: Session, account: AccountRow) -> None:
    BRAKE.succeeded(_reauth_keys(account))
    accounts.note_success(db, account)


def fresh_session(request: Request) -> bool:
    """The session of this request began within ``FRESH_MINUTES``: a fresh sign-in (the shared module's window)."""
    session = session_of(request)
    return clock.now() - session.created_at <= timedelta(minutes=FRESH_MINUTES)


def fresh_from_provider(request: Request, db: Session, row: AccountRow) -> None:
    """An account without a password of its own confirms by a fresh sign-in at its provider: refused with
    ``sign_in_again`` (and the providers to sign in with) when the session is older (a session that sets up the second
    factor right after the sign-in is one)."""
    if session_of(request).stage != STAGE_FULL or fresh_session(request):
        return
    providers = [
        {"slug": entry.slug, "label": entry.label}
        for entry in db.scalars(
            select(OidcProvider).join(OidcLink, OidcLink.provider_id == OidcProvider.id)
            .where(OidcLink.account_id == row.id, OidcProvider.enabled.is_(True))
            .order_by(OidcProvider.position, OidcProvider.id)
        )
    ]
    raise error("sign_in_again", "Sign in again through the provider, then try once more.", 403,
                minutes=FRESH_MINUTES, providers=providers)


def has_password(row: AccountRow) -> bool:
    return row.sign_in == SIGN_IN_PASSWORD and bool(row.password_hash)


def confirmed_without_password(request: Request, db: Session, row: AccountRow) -> bool:
    """For the module's ``actor_confirmed``: an account with a password confirms with it (False here, the module
    checks); one without proves it is still them by a fresh sign-in at its provider (True, or refused)."""
    if has_password(row):
        return False
    fresh_from_provider(request, db, row)
    return True


def confirm_self(request: Request, db: Session, row: AccountRow, password: str) -> None:
    """The person once more, before a change to their own way in: the password, counted like a sign-in. An account
    without a password (it comes through the provider) shows itself by a sign-in of the last few minutes instead; a
    session right after the sign-in, still setting up its second factor, is that."""
    if has_password(row):
        reauth_guard(request, row)
        if not accounts.check_password(row, password):
            reauth_failed(request, db, row)
            raise error("wrong_password", "The current password is wrong.", 401)
        reauth_succeeded(request, db, row)
        return
    fresh_from_provider(request, db, row)


# --- The brake per address --------------------------------------------------------------------------------------------
#
# Five failures from one address, of any kind that lets somebody in (a password, a code, a recovery code, a passkey, a
# setup code, an invitation), and the address rests a quarter of an hour. A sign-in that works does not reset it:
# whoever has an account would otherwise reset it between guesses at others.
#
# Behind a proxy nexdiary was not told about, every sender looks like the proxy: five failures of a stranger would keep
# the whole family out. There the count goes by the proxy and the last address it names (most likely the sender),
# and the proxy as a whole gets more room (``UNKNOWN_PROXY_FREE``): made-up headers from a sender without a proxy
# buy no more than that. "Ready for the internet?" warns while it is so.

#: Failures the whole of a proxy nexdiary does not know may cause before it rests.
UNKNOWN_PROXY_FREE = 30


def address_keys(request: Request) -> list[tuple[str, int]]:
    """The counts a failure of this request goes to, with the failures each lets pass."""
    if not behind_unknown_proxy(request):
        return [("addr:" + client_ip(request), brake.FREE)]
    peer = normal_address(request.client.host if request.client else "-")
    hops = [hop.strip() for hop in request.headers.get("x-forwarded-for", "").split(",") if hop.strip()]
    last = normal_address(hops[-1])[:64] if hops else "-"
    return [("addr:" + peer + "|" + last, brake.FREE), ("proxy:" + peer, UNKNOWN_PROXY_FREE)]


def too_many(wait: int) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail=detail("too_many_attempts", "Too many attempts. Try again later.", retry_after=wait),
        headers={"Retry-After": str(wait)},
    )


def address_guard(request: Request, *extra: str) -> None:
    """429 while the address (or one of ``extra`` keys) rests."""
    keys = [*address_keys(request), *((key, brake.FREE) for key in extra if key)]
    wait = max((brake.wait_seconds(key, free) for key, free in keys), default=0)
    if wait:
        raise too_many(wait)


def address_failed(request: Request, *extra: str) -> None:
    for key, free in [*address_keys(request), *((key, brake.FREE) for key in extra if key)]:
        brake.failed(key, free)


def confirm_operator(
    request: Request, db: Session, operator: AccountRow, password: str, *, settle: bool = True
) -> None:
    """The operator's password once more, before an act a stolen session must not be enough for: carrying a backup
    away, making another account a link for a new password, taking its second factor, changing a role or a name,
    deleting an account. An operator who signs in through the provider has no password here and confirms with a fresh
    sign-in there (the shared module's five minutes).

    A right password counts as a success (the failures so far are forgotten) only when ``settle`` is set. An act that
    asks for a second factor on top passes ``settle=False`` and calls ``reauth_succeeded`` itself once the factor
    passed too: else a right password would wipe the count before each guess at the code."""
    row = db.get(AccountRow, operator.id)
    assert row is not None
    if not has_password(row):
        fresh_from_provider(request, db, row)
        return
    reauth_guard(request, row)
    if not accounts.check_password(row, password):
        reauth_failed(request, db, row)
        raise error("wrong_password", "The current password is wrong.", 401)
    if settle:
        reauth_succeeded(request, db, row)
