"""Setting up the first account, signing in and out, a forgotten password, the own account and its signed-in devices,
and the operator's list of accounts.

Setup, sign-in, the profile, a forgotten password and the operator's acts on accounts run through the shared account
module (``vendor/nexkonten``, store ``services/konten_store.py``), the same in every nex app; the routes and their
field names stay as 0.12.0 had them (``name`` is the username, at sign-in "Username or email"; answers only gain
fields, old error codes stay: ``konten_store.OLD_CODES``).

Every way in ends in ``start``: an account that needs a second factor and has none gets a session that may only set
it up (``STAGE_SETUP``); after the code and the recovery codes, ``/api/auth/setup/done`` swaps it for a full one.
Invitations are in ``routers/invites.py``, links for a new password in ``routers/resets.py``, the second factor in
``routers/totp.py``, passkeys in ``routers/passkeys.py``.

⚠️ Nothing here touches a key of a diary: a new name or a new password leaves ``user_keys`` as it is.
"""

from __future__ import annotations

import logging
import secrets
import unicodedata
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import delete, func, select

from .. import __version__, clock
from ..config import get_settings
from ..db import SessionLocal
from ..deps import (
    Account,
    DbSession,
    OperatorAccount,
    address_failed,
    address_guard,
    behind_unknown_proxy,
    client_ip,
    confirm_operator,
    confirmed_without_password,
    fresh_session,
    has_password,
    reauth_failed,
    reauth_guard,
    reauth_succeeded,
    session_of,
    whats_new_viewer,
)
from ..errors import detail, error
from ..models import OPERATOR, ROLES, STAGE_CODES, STAGE_FULL, STAGE_SETUP, AuthSession, FormerName, Photo
from ..models import Account as AccountRow
from ..models import Day as DayRow
from ..security import (
    DEVICE_COOKIE,
    DEVICE_DAYS,
    MIN_PASSWORD,
    SESSION_COOKIE,
    end_all_sessions,
    end_session,
    hash_token,
    server_key,
    session_account,
    start_session,
)
from ..security import _entry_account as old_device_entry
from ..services import (
    accounts,
    autowrite,
    diary,
    family,
    kontenpost,
    locales,
    notices,
    quota,
    reminders,
    settings_service,
    totp,
    updates,
)
from ..services.accounts import AccountError
from ..services.konten_store import KontenStore, offered
from ..services.oidc_store import SqlStore, linked_providers
from ..vendor import nexkonten, nexwasneu
from ..vendor.nexkonten import login as konten_login
from ..vendor.nexkonten import manage, profiles
from ..vendor.nexkonten import sessions as konten_sessions
from ..vendor.nexkonten import setup as konten_setup
from ..vendor.nexoidc import providers

logger = logging.getLogger("nexdiary.auth")

router = APIRouter(prefix="/api", tags=["auth"])

#: The languages inside the frontend; others come as files from the operator.
SHIPPED = ("en", "de", "fr")
#: Names a sign-in waiting for its second factor (``services/totp.py``), and nothing else.
PENDING_COOKIE = "nexdiary_2fa" + get_settings().cookie_name_suffix()


class SetupIn(BaseModel):
    #: The username (field ``name`` as in 0.12.0); left out, a suggestion from the display name.
    name: str | None = Field(default=None, max_length=64)
    #: The display name (since the shared account module); left out, the username stands in (a page of 0.12.0).
    display_name: str | None = Field(default=None, max_length=200)
    email: str = Field(default="", max_length=255)
    password: str = Field(max_length=200)
    #: The password typed a second time; checked when given (see ``check_confirm``).
    password_confirm: str | None = Field(default=None, max_length=200)
    #: The browser's language, silently (no field on the page).
    language: str = Field(default="", max_length=16)
    #: The setup code from the server's log (or NEXDIARY_SETUP_TOKEN).
    code: str = Field(default="", max_length=200)
    #: "Nach neuen Versionen sehen" (updates U1), ticked on the page; left out (a page of 0.12.0), nothing is stored
    #: and the daily check stays on as before.
    update_check: bool | None = None


class LoginIn(BaseModel):
    #: "Username or email" (the field kept its name): an address is looked up by its @; up to 254 characters.
    name: str = Field(max_length=254)
    password: str = Field(max_length=200)
    #: "Stay signed in on this device": the session lasts until it was not used for 30 days. Without, it ends with
    #: the browser, and after twelve hours at the latest.
    remember: bool = True


class PasswordChangeIn(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)
    #: The new password typed a second time; checked when given.
    password_confirm: str | None = Field(default=None, max_length=200)


class LanguageIn(BaseModel):
    language: str = Field(max_length=16)


class ProfileIn(BaseModel):
    #: Left out, it stays as it is; empty shows the username.
    display_name: str | None = Field(default=None, max_length=200)
    #: A new username (since the shared account module).
    name: str | None = Field(default=None, max_length=64)
    #: A new address (since the shared account module); "" takes it away.
    email: str | None = Field(default=None, max_length=255)
    #: The own password, for a new username or address of an account that has one.
    password: str = Field(default="", max_length=200)


class SwitchIn(BaseModel):
    on: bool


#: Longest display name, in characters.
DISPLAY_NAME_MAX = 80


def check_display_name(value: str) -> str:
    """The checks of 0.12.0 with their codes (``display_name_invalid``, ``display_name_too_long``), before the shared
    module cleans the name and checks it is unique.

    Format characters (Unicode Cf: the right-to-left override, zero-width spaces) let a name read other than it is.
    """
    if any(ord(char) < 32 or ord(char) == 127 or unicodedata.category(char) == "Cf" for char in value):
        raise error("display_name_invalid", "A display name cannot hold control or invisible characters.", 422)
    clean = " ".join(value.split())
    if len(clean) > DISPLAY_NAME_MAX:
        raise error(
            "display_name_too_long", f"Use at most {DISPLAY_NAME_MAX} characters.", 422, maximum=DISPLAY_NAME_MAX
        )
    return clean


def secure_cookie(request: Request) -> bool:
    mode = get_settings().cookie_secure.lower()
    if mode == "on":
        return True
    if mode == "off":
        return False
    # The scheme as ``ForwardedProtoMiddleware`` left it: the connection's own, or the rightmost value of
    # ``X-Forwarded-Proto`` from a proxy in ``NEXDIARY_TRUSTED_PROXIES``, never the header of anybody else (the shared
    # sign-in module README, "Hinter einem Proxy"). Behind a proxy nexdiary was not told about: ``on``.
    return request.url.scheme == "https"


#: How long the browser keeps the cookie of a session that stays: as long as browsers allow (400 days). The server
#: decides when it ends: 30 days without use.
LONG_COOKIE_DAYS = 400


def _set_cookie(response: Response, request: Request, token: str, remember: bool) -> None:
    # Without "stay signed in" a cookie for the browser's session only: it goes when the browser closes.
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=LONG_COOKIE_DAYS * 86400 if remember else None,
        httponly=True,
        samesite="lax",
        secure=secure_cookie(request),
        path="/",
    )


def fail(exc: AccountError | nexkonten.AccountError) -> HTTPException:
    """A refusal of nexdiary's own account code or of the shared module, in nexdiary's form: the module's codes answer
    under the names 0.12.0 used where it had others (``public_code``); a brake answers 429 with ``Retry-After``."""
    code = getattr(exc, "public_code", exc.code)
    values = dict(getattr(exc, "extra", {}) or {})
    if exc.code == "too_many_attempts":
        wait = int(values.get("retry_after") or 1)
        return HTTPException(status_code=429, detail=detail(code, exc.message, **values),
                             headers={"Retry-After": str(wait)})
    return error(code, exc.message, exc.status, **values)


def check_password(password: str) -> None:
    """The rule for a password set from now on (the module's: at least 12 characters)."""
    try:
        nexkonten.names.check_password_rule(password)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc


def check_confirm(password: str, confirm: str | None) -> None:
    """A new password typed twice must be the same twice. The web pages send the second one; a client that leaves it
    out (a script, a page of 0.12.0) is not checked, since only a person typing can mistype."""
    if confirm is not None and confirm != password:
        raise error("password_mismatch", "The passwords do not match.", 422, field="password_confirm")


#: The language the page is shown in, sent by the interface with every request.
LANGUAGE_HEADER = "x-nexdiary-language"


def _known(language: str) -> bool:
    return language in SHIPPED or language in {item.code for item in locales.available()}


def interface_language(request: Request) -> str:
    """The language of the page that asks: the one the interface names (``X-Nexdiary-Language``), else the first of
    the browser's languages nexdiary has; empty when none fits."""
    named = request.headers.get(LANGUAGE_HEADER, "").strip()[:16]
    if named and _known(named):
        return named
    for part in request.headers.get("accept-language", "").split(",")[:20]:
        code = part.split(";")[0].strip()
        for candidate in (code, code.split("-")[0].lower()):
            if candidate and _known(candidate):
                return candidate
    return ""


def check_language(language: str) -> str:
    """Empty (the browser decides) or a language nexdiary has."""
    if language and language not in SHIPPED and language not in {item.code for item in locales.available()}:
        raise error("unknown_language", "nexdiary does not have this language.", 422)
    return language


def _former_name(db: Any, account_id: int) -> str:
    """The username the account had before its last change ("formerly …" under the field), "" for none."""
    return db.scalar(select(FormerName.name).where(FormerName.account_id == account_id)
                     .order_by(FormerName.id.desc()).limit(1)) or ""


def account_view(account: AccountRow) -> dict[str, Any]:
    """The own account as every page of 0.12.0 read it, and what the shared module adds (answers only gain fields)."""
    with SessionLocal() as db:
        keys = totp.passkey_count(db, account.id)
        store = KontenStore(db)
        pending = store._pending(account.id)
        former = _former_name(db, account.id)
        # The same answer the lock gives (``totp.setup_required``): with the way this session came in.
        state = nexkonten.factor.state(store, account.id, provider_checked=bool(account.provider_checked))
        listed = store.get_account(account.id)
        needs_proof = listed is not None and profiles.needs_proof(listed, mail_server=kontenpost.can_mail(db))
    on = bool(account.totp_secret_enc) or keys > 0
    offer = offered(account)
    return {
        "id": account.id,
        "name": account.name,
        "display_name": account.display_name,
        # "What's new" (block X3): the running version and the one the account has read.
        "version": __version__,
        "whats_new_seen": account.whats_new_seen,
        "role": account.role,
        "sign_in": account.sign_in,
        "has_password": has_password(account),
        "email": account.email,
        # The address counts (signing in, a forgotten password, notices); proven by a link; one waiting for its link.
        "email_confirmed": bool(account.email) and bool(account.email_confirmed),
        "email_proven": bool(account.email) and bool(account.email_proven),
        "email_source": account.email_source or "",
        # konten 1.1.0 (E23): an address entered since the update, never proven by a link, with a mail server there:
        # the profile shows "Address not confirmed yet" with "Send link".
        "email_needs_proof": needs_proof,
        "pending_email": pending,
        "former_name": former,
        # The address a sign-in provider knows the account by, offered on the profile.
        "provider_email": offer,
        "provider_email_from": (account.offered_email_provider or "") if offer else "",
        "language": account.language,
        # A second factor of any kind: a code from an app (``totp``) or a passkey.
        "two_factor": on,
        "totp": bool(account.totp_secret_enc),
        "passkeys": keys,
        "two_factor_recovery_left": len(totp.load_recovery(account.totp_recovery)) if on else 0,
        # "On" or "Off" beside the heading of the second factor (``SECOND_FACTOR_STATE`` of the module).
        "factor_state": state,
        # NEXDIARY_SECOND_FACTOR_OFF: the emergency hammer holds, no second factor is asked of anybody.
        "second_factor_off": nexkonten.factor.switched_off(),
        # A password set through a link: the page lists the ways in that stayed, until put away; and says so once
        # when the operator (or the command on the server) made the link.
        "new_password_origin": account.new_password_origin or "",
        "password_reset_notice": bool(account.password_reset_notice),
        "password_changed_at": account.password_changed_at.isoformat() if account.password_changed_at else None,
        "created_at": account.created_at.isoformat(),
        "last_seen_at": account.last_seen_at.isoformat() if account.last_seen_at else None,
        "avatar": account.avatar_at.isoformat() if account.avatar_at else None,
        "profile": profile_of(account.profile),
        # What the operator allows this account (on from the start): the AI, a connection to Immich.
        "ai_allowed": bool(account.ai_allowed),
        "immich_allowed": bool(account.immich_allowed),
    }


#: Where the cookie of known browsers goes: the sign-in with a password and the returns from the providers (every one
#: of them is below ``/api/oidc``), nowhere else.
DEVICE_PATHS = ("/api/oidc", "/api/auth")


def browser_mark(db: Any, request: Request, account_id: int) -> str:
    """The mark of a browser that signed in as this account before, "" for none: a mark of the shared module, or an
    entry of 0.12.0 (``<id>.<nonce>.<mark>``, read for one version so that owners stay known)."""
    cookie = request.cookies.get(DEVICE_COOKIE, "")
    if not cookie:
        return ""
    try:
        key = KontenStore(db).device_key(account_id)
    except LookupError:
        return ""
    db.commit()
    return konten_sessions.known_mark(cookie[:2000], server_key(), key,
                                      older=lambda entry: old_device_entry(entry) == account_id)


def remember_device(db: Any, request: Request, response: Response, account: AccountRow) -> bool:
    """This browser is known for the account from now on: a lock that strangers cause by guessing does not keep it
    out, the brake counts it in a pot of its own, and signing in from it again is no new sign-in. Gives whether it
    was known before."""
    known = bool(browser_mark(db, request, account.id))
    mark = konten_sessions.mark(server_key(), KontenStore(db).device_key(account.id))
    db.commit()
    value = konten_sessions.add_mark(request.cookies.get(DEVICE_COOKIE, "")[:2000], mark)
    for path in DEVICE_PATHS:
        response.set_cookie(DEVICE_COOKIE, value, max_age=DEVICE_DAYS * 86400, httponly=True, samesite="lax",
                            secure=secure_cookie(request), path=path)
    return known


def start(
    db: DbSession, request: Request, response: Response, account: AccountRow, *, remember: bool = True,
    provider_checked: bool = False,
) -> str:
    """The session of a sign-in that went through, by any way; gives its stage.

    An account that must set up a second factor first gets a session that may do only that, for a quarter of an hour,
    and nothing else happens yet. A full session brings the cookies and, when this browser is new for the account, the
    notice to the other devices and the address that counts (``services/notices.py``). ``provider_checked``: the
    sign-in came through a provider whose entry checks the second factor itself; the session is not sent to set one up
    (``totp.setup_required``)."""
    # The browser's language at the account (konten 1.2.0; every way in passes here: password, second factor, passkey,
    # provider, setup, invitation, the confirmed second factor): a mail to an account without a language of its own
    # speaks it. The module commits; whatever the way in wrote before is written for good here anyway.
    profiles.note_browser_language(KontenStore(db), account.id, request.headers.get("accept-language", ""))
    agent = request.headers.get("user-agent", "")
    account.provider_checked = provider_checked
    if totp.setup_required(db, account):
        token = start_session(db, account, client_ip(request), agent, remember=remember, stage=STAGE_SETUP)
        _set_cookie(response, request, token, False)
        return STAGE_SETUP
    first = not account.signed_in_before
    account.signed_in_before = True
    known = remember_device(db, request, response, account)
    token = start_session(db, account, client_ip(request), agent, remember=remember,
                          provider_checked=provider_checked)
    _set_cookie(response, request, token, remember)
    notices.new_sign_in(account, client_ip(request), agent, first=first, known=known)
    return STAGE_FULL


def sign_in(
    db: DbSession, request: Request, response: Response, account: AccountRow, *, remember: bool = True
) -> dict[str, Any]:
    stage = start(db, request, response, account, remember=remember)
    if stage == STAGE_SETUP:
        logger.info("Signed in, second factor to be set up first name=%s", account.name)
    else:
        logger.info("Signed in name=%s", account.name)
    return {**account_view(account), "session_stage": stage,
            "second_factor_setup_required": stage == STAGE_SETUP}


@router.get("/setup", summary="Does nexdiary still need its first account, and is this browser signed in?")
def setup_state(request: Request, db: DbSession) -> dict[str, Any]:
    # ``signed_in`` lets the page ask for the account only when there is one: a 401 would show as an error in the
    # browser's console on every visit of the sign-in page.
    return {
        "needs_setup": accounts.count(db) == 0,
        # The first account needs the setup code from the server's log.
        "code_required": True,
        "signed_in": session_account(db, request.cookies.get(SESSION_COOKIE)) is not None,
        "version": __version__,
        "min_password": MIN_PASSWORD,
    }


@router.post("/setup", summary="Create the operator account")
def setup(payload: SetupIn, request: Request, response: Response, db: DbSession) -> dict[str, Any]:
    """Through the shared module (``setup.setup``): the code first, then display name, username, address, password.
    A page of 0.12.0 sends ``name`` and no display name: the username stands in for it."""
    key = "setup:" + client_ip(request)
    address_guard(request, key)
    language = check_language(payload.language) or interface_language(request)
    check_confirm(payload.password, payload.password_confirm)
    shown = payload.display_name if payload.display_name is not None and payload.display_name.strip() else (
        payload.name or "")
    username = payload.name if payload.name is not None else nexkonten.names.suggest_username(shown)
    try:
        done = konten_setup.setup(
            KontenStore(db), code=payload.code, display_name=shown, username=username, email=payload.email,
            password=payload.password, language=language, browser=request.headers.get("accept-language", ""),
        )
    except nexkonten.AccountError as exc:
        if exc.code == "setup_code_wrong":
            address_failed(request, key)
            logger.warning("Setup refused: wrong setup code")
        raise fail(exc) from exc
    account = db.get(AccountRow, int(done.account.id))
    assert account is not None
    if payload.update_check is not None:
        # Stored only while nothing is (an installation from before keeps its value).
        updates.at_setup(payload.update_check)
    return sign_in(db, request, response, account)


@router.get("/auth/methods", summary="How one can sign in here (no sign-in needed)")
def methods(request: Request, db: DbSession) -> dict[str, Any]:
    from ..services import passkeys

    values = settings_service.get_all(db)
    return {
        "password": bool(values["password_login"]),
        # The buttons of the sign-in page: slug and label of each active provider, nothing else (vendor/nexoidc).
        "providers": providers.public_list(SqlStore(db)),
        # Passkeys work under the public https address, or on localhost, while the operator allows them.
        "passkeys": bool(values["passkeys_allowed"]) and passkeys.available(db, request.url.hostname),
        # "Forgot your password?" by mail: a mail server, the public address and signing in by password.
        "forgot": bool(values["password_login"]) and kontenpost.can_mail(db),
    }


def park(request: Request, response: Response, db: DbSession, account: AccountRow, remember: bool,
         *, code: bool = True) -> dict[str, Any]:
    """The first step went through and the account has a second factor: nothing opens yet. The browser gets a
    short-lived cookie that names the waiting sign-in and nothing else, and learns which factors it may give.
    ``code`` False: the second step is a passkey only and no recovery code is left (the operator asks a second factor
    of everybody and the account's is a passkey)."""
    response.set_cookie(
        PENDING_COOKIE,
        totp.start_pending(account.id, remember),
        max_age=totp.PENDING_SECONDS,
        httponly=True,
        samesite="lax",
        secure=secure_cookie(request),
        path="/api/auth",
    )
    logger.info("First step passed, second factor waiting name=%s", account.name)
    answer: dict[str, Any] = {"second_factor": True, "totp": bool(account.totp_secret_enc),
                              "passkey": totp.passkey_count(db, account.id) > 0}
    if not code:
        answer["code"] = False
    return answer


@router.post("/auth/login", summary="Sign in with username or email and password")
def login(payload: LoginIn, request: Request, response: Response, db: DbSession) -> dict[str, Any]:
    """The shared account module checks (``login.authenticate``): one answer for everything wrong, as long for an
    unknown name as for a wrong password, failures counted at the account and its lock after ten (a browser that
    signed in as the account before passes the lock).

    The brake counts in the module's two pots, the sender (30 free) and the account it names (or what was typed, five
    free); a browser that knows the account counts in a pot of its own. A full sender's pot answers 429
    ``Retry-After``. A full pot of the account answers like a wrong password, ``wrong_credentials``, the same for a
    name that is none (``login.sign_in``)."""
    ip = client_ip(request)
    behind_unknown_proxy(request)
    store = KontenStore(db)
    meant = konten_login.resolve_login(store, payload.name)
    mark = browser_mark(db, request, int(meant.id)) if meant is not None else ""
    password = payload.password
    if not settings_service.get(db, "password_login") and (meant is None or not meant.operator):
        # Password sign-in off: only the operator keeps the password as the way in when the provider is down. Anybody
        # else's password is not checked at all, the attempt goes the way of a wrong one (the same answer, brake, count
        # and time): an answer of its own after the right password would tell whether a guess was right.
        password = "off:" + secrets.token_urlsafe(32)
    try:
        # The module's brake and check in one (``login.sign_in``): a waiting count of the account answers like a wrong
        # password, only a full count of the sender with 429.
        konto = konten_login.sign_in(store, payload.name, password, sender=ip, browser=mark)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    account = db.get(AccountRow, int(konto.id))
    assert account is not None
    if not settings_service.get(db, "password_login") and account.role != OPERATOR:
        # Never reached (a random password above), kept as the last word should the operator's role change meanwhile.
        raise error("password_login_off", "Sign-in with a password is turned off.", 403)
    step = nexkonten.common.next_step(store, konto)
    if step in (nexkonten.NEXT_SECOND_FACTOR, nexkonten.NEXT_PASSKEY):
        # With a second factor, only the code ends the count of failures (``login.succeeded``): otherwise whoever
        # knows the password could guess codes forever, a new password step before each lockout.
        # ``code`` False only where the passkey is the second step and no recovery code is left: with codes left the
        # code step takes one (konten 1.4.0, the same in every app).
        code = step == nexkonten.NEXT_SECOND_FACTOR or bool(store.recovery_hashes(account.id))
        return park(request, response, db, account, payload.remember, code=code)
    konten_login.succeeded(store, account.id)
    return sign_in(db, request, response, account, remember=payload.remember)


@router.post("/auth/setup/done", summary="The recovery codes are kept: the session that set up the second factor "
             "becomes a full one")
def setup_done(request: Request, response: Response, account: Account, db: DbSession) -> dict[str, Any]:
    info = session_of(request)
    if info.stage != STAGE_CODES:
        raise error("not_in_setup", "There is nothing to confirm.", 409)
    row = db.get(AccountRow, account.id)
    assert row is not None
    # A new token for the full session: what was known of the one before (it lived through the setup) opens nothing.
    gone = db.execute(delete(AuthSession).where(
        AuthSession.token_hash == hash_token(request.cookies.get(SESSION_COOKIE) or ""),
        AuthSession.stage == STAGE_CODES))
    db.commit()
    if int(getattr(gone, "rowcount", 0) or 0) != 1:
        # A second click at the same moment: the first one made the session.
        raise error("not_in_setup", "There is nothing to confirm.", 409)
    stage = start(db, request, response, row, remember=info.remember)
    logger.info("Second factor set up, signed in name=%s", row.name)
    return {**account_view(row), "session_stage": stage, "second_factor_setup_required": False}


@router.post("/auth/setup/codes", summary="New recovery codes while they wait to be confirmed (a reload lost them)")
def setup_codes(request: Request, account: Account, db: DbSession) -> dict[str, Any]:
    """Shown once, the codes are gone with a reload of the page. Until the person confirms they are kept, this session
    (which set up the second factor a moment ago) may make new ones; the old ones stop working."""
    if session_of(request).stage != STAGE_CODES:
        raise error("not_in_setup", "There is nothing to confirm.", 409)
    row = db.get(AccountRow, account.id)
    assert row is not None
    codes = totp.generate_recovery_codes()
    row.totp_recovery = totp.recovery_hashes(codes)
    db.commit()
    logger.info("Recovery codes made again during the setup name=%s", row.name)
    return {"recovery_codes": codes}


@router.post("/auth/logout", status_code=204, summary="Sign out in this browser")
def logout(request: Request, response: Response, db: DbSession) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    account = session_account(db, token)
    end_session(db, token)
    if account is not None:
        logger.info("Signed out name=%s", account.name)
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.post("/auth/logout-all", status_code=204, summary="Sign out every other browser of the own account")
def logout_everywhere(request: Request, account: Account, db: DbSession) -> None:
    """"Sign out everywhere else": every other browser and sign-in waiting for its code; API tokens, passkeys and the
    devices for web push stay."""
    konten_sessions.sign_out_everywhere(KontenStore(db), account.id, keep_uid=session_of(request).uid)
    db.commit()
    logger.info("All other sessions ended by their owner name=%s", account.name)


@router.get("/auth/me", summary="The signed-in account, and what this server offers it")
def me(request: Request, account: Account, db: DbSession) -> dict[str, Any]:
    from ..services import passkeys

    stage = session_of(request).stage
    return {
        **account_view(account),
        "mail": kontenpost.configured(db),
        # A link for a new address can go out (a mail server and the public address); without, an address counts at
        # once.
        "mail_links": kontenpost.can_mail(db),
        "session_stage": stage,
        "second_factor_setup_required": stage != STAGE_FULL or totp.setup_required(db, account),
        # The last factor cannot go while the operator requires one (``routers/totp``, the module's
        # ``passkeys.remove``), whatever way this session came in; not where the account is spared
        # (``provider_checks_factor``: no password and no passkey possible here, konten 1.4.0).
        "second_factor_required": bool(settings_service.get(db, "two_factor_required"))
        and not nexkonten.factor.switched_off() and not KontenStore(db).provider_checks_factor(account.id),
        "passkeys_allowed": bool(settings_service.get(db, "passkeys_allowed")),
        # konten 1.1.0 (E49): whether the box "Passkeys" under Security offers "Add a passkey" (a public https
        # address, or the page on localhost), else it says what is missing (``passkeys.can_add`` of the module).
        "passkeys_can_add": passkeys.available(db, request.url.hostname),
        "min_password": MIN_PASSWORD,
        # Signed in at a provider within the last minutes: an account without a password may confirm with that.
        "fresh_sign_in": fresh_session(request),
    }


# --- The own signed-in devices ----------------------------------------------------------------------------------------


@router.get("/auth/sessions", summary="Where the own account is signed in: browser on its system, network, last use")
def sessions(request: Request, account: Account, db: DbSession) -> list[dict[str, Any]]:
    """The module's list ("Firefox on Linux", never the stored User-Agent), this browser first, with the fields of
    0.12.0 beside (``id``, ``device``, ``network``, ``here``, ``phone``, ``remember``)."""
    here = session_of(request).uid
    language = interface_language(request) or account.language or "en"
    listing = konten_sessions.listing(KontenStore(db), account.id, here, language=language[:2].lower())
    rows = {row.uid: row for row in db.scalars(select(AuthSession).where(AuthSession.account_id == account.id))}
    found = []
    for item in listing:
        row = rows.get(str(item["uid"]))
        found.append({
            **item,
            "id": item["uid"],
            "device": item["label"],
            "phone": notices.system_of(row.user_agent or "") in ("iPhone", "Android") if row else False,
            "network": notices.network_of(row.ip, language) if row else "",
            "remember": bool(row.remember) if row else True,
            "here": bool(item["current"]),
        })
    # This device first, then the others by their last use.
    return sorted(found, key=lambda item: not item["here"])


SessionUid = Annotated[str, Path(min_length=16, max_length=32, pattern=r"^[0-9a-f]{16,32}$")]


@router.delete("/auth/sessions/{uid}", status_code=204, summary="Sign out one of the own devices")
def end_one(uid: SessionUid, request: Request, account: Account, db: DbSession) -> None:
    if uid == session_of(request).uid:
        raise error("this_session", "To sign out here, use Sign out.", 409)
    # Only a session of the own account: another account's looks exactly like one that does not exist.
    if not konten_sessions.sign_out(KontenStore(db), account.id, uid):
        raise error("not_found", "No such session.", 404)
    db.commit()
    logger.info("A device signed out by its owner name=%s", account.name)


@router.get("/auth/access", summary="What still has access after a password set through a link")
def remaining_access(account: Account, db: DbSession) -> dict[str, Any]:
    row = db.get(AccountRow, account.id)
    assert row is not None
    return {
        "origin": row.new_password_origin or "",
        "access": [
            {"id": str(item.id), "kind": item.kind, "label": item.label,
             "last_used_at": item.last_used_at.isoformat() if item.last_used_at else None}
            for item in KontenStore(db).list_access(account.id)
        ],
    }


@router.post("/auth/access/disconnect", summary="Disconnect all: every API token and passkey of the account")
def disconnect_all(request: Request, account: Account, db: DbSession) -> dict[str, Any]:
    """Only from a session of the last minutes (the person signed in anew with the new password)."""
    if not fresh_session(request):
        raise error("sign_in_again", "Sign in again first: this needs a sign-in from the last minutes.", 403,
                    minutes=nexkonten.common.FRESH_SIGN_IN_MINUTES)
    count = nexkonten.resets.disconnect_all(KontenStore(db), account.id)
    row = db.get(AccountRow, account.id)
    assert row is not None
    row.new_password_origin = ""
    db.commit()
    return {"disconnected": count}


@router.post("/auth/access/seen", summary="The list of what still has access is put away")
def remaining_access_seen(account: Account, db: DbSession) -> dict[str, Any]:
    row = db.get(AccountRow, account.id)
    assert row is not None
    row.new_password_origin = ""
    db.commit()
    return account_view(row)


@router.post("/me/password-reset-notice/seen",
             summary="The notice that the password was set through the operator's link is read")
def password_reset_notice_seen(account: Account, db: DbSession) -> dict[str, Any]:
    row = db.get(AccountRow, account.id)
    assert row is not None
    row.password_reset_notice = False
    db.commit()
    return account_view(row)


@router.put("/auth/password", status_code=204, summary="Change the own password")
def change_password(payload: PasswordChangeIn, request: Request, response: Response, account: Account,
                    db: DbSession) -> None:
    row = db.get(AccountRow, account.id)
    assert row is not None
    if not has_password(row):
        raise error("oidc_account", "This account signs in through OIDC.", 409)
    check_password(payload.new)
    check_confirm(payload.new, payload.password_confirm)
    reauth_guard(request, row)
    try:
        accounts.change_password(db, row, payload.current, payload.new)
    except AccountError as exc:
        if exc.code == "wrong_password":
            reauth_failed(request, db, row)
        raise fail(exc) from exc
    reauth_succeeded(request, db, row)
    # Other browsers must sign in again and are not known any more; this one stays, and stays known.
    end_all_sessions(db, row.id, except_token=request.cookies.get(SESSION_COOKIE))
    KontenStore(db).renew_device_key(row.id)
    db.commit()
    db.refresh(row)
    remember_device(db, request, response, row)
    logger.info("Password changed, every other session ended name=%s", row.name)


# --- The profile ----------------------------------------------------------------------------------------------------


def change_address(db: DbSession, row: AccountRow, address: str, *, password: str, fresh: bool) -> str:
    """A new address through the shared module (``profiles.change_email``): with the own password, and with a mail
    server and the public address it waits for the link sent there (at once; a server that does not take it leaves
    nothing waiting, 502 ``mail_failed``); without, it counts at once. "" takes the address away. The address that
    now waits for its link, "" for none."""
    store = KontenStore(db)
    changed = profiles.change_email(store, row.id, address, password=password, actor_confirmed=fresh,
                                    mail=kontenpost.can_mail(db))
    if changed.mail is not None:
        try:
            kontenpost.send_now(db, changed.mail, keep=False)
        except kontenpost.MailError as exc:
            profiles.withdraw_email_change(KontenStore(db), row.id)
            raise error(exc.code, "The mail server did not take the mail.", 409 if exc.code == "mail_off" else 502) \
                from exc
        logger.info("Address confirmation sent name=%s", row.name)
    kontenpost.send_later(changed.notice)
    return changed.pending


@router.put("/me/profile", summary="The own display name, username and address; one Save for all")
def set_profile(payload: ProfileIn, request: Request, account: Account, db: DbSession) -> dict[str, Any]:
    """Field by field, through the shared module: the display name without a password (it may be empty: then the
    username shows), a new username and a new address with the own password (an account without one: a fresh
    sign-in at its provider). Nothing of a diary moves: everything hangs on the account's id."""
    row = db.get(AccountRow, account.id)
    assert row is not None
    changes_email = payload.email is not None and payload.email.strip().lower() != (row.email or "").lower()
    changes_name = payload.name is not None and payload.name.strip().lower() != row.name.lower()
    store = KontenStore(db)
    try:
        if payload.display_name is not None:
            shown = check_display_name(payload.display_name)
            if shown != row.display_name:
                profiles.change_display_name(store, row.id, shown, actor_id=row.id)
        fresh = confirmed_without_password(request, db, row) if (changes_email or changes_name) else False
        if changes_name:
            notice = profiles.change_username(store, row.id, payload.name or "", actor_id=row.id,
                                              password=payload.password, actor_confirmed=fresh)
            kontenpost.send_later(notice)
            logger.info("Username changed by its owner account_id=%s", row.id)
        if changes_email:
            change_address(db, row, payload.email or "", password=payload.password, fresh=fresh)
    except nexkonten.AccountError as exc:
        db.rollback()
        raise fail(exc) from exc
    db.refresh(row)
    return account_view(row)


@router.post("/me/email/resend", summary="Send the link for the address that waits once more")
def resend_email_link(account: Account, db: DbSession) -> dict[str, Any]:
    try:
        mail = profiles.resend_email_link(KontenStore(db), account.id)
        kontenpost.send_now(db, mail, keep=False)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    except kontenpost.MailError as exc:
        raise error(exc.code, "The mail server did not take the mail.", 409 if exc.code == "mail_off" else 502) \
            from exc
    row = db.get(AccountRow, account.id)
    assert row is not None
    return account_view(row)


@router.post("/me/email/prove", summary="Send a link that proves the own address (konten 1.1.0)")
def prove_email_link(account: Account, db: DbSession) -> dict[str, Any]:
    try:
        mail = profiles.prove_email(KontenStore(db), account.id)
        kontenpost.send_now(db, mail, keep=False)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    except kontenpost.MailError as exc:
        raise error(exc.code, "The mail server did not take the mail.", 409 if exc.code == "mail_off" else 502) \
            from exc
    row = db.get(AccountRow, account.id)
    assert row is not None
    return account_view(row)


@router.delete("/me/email/pending", summary="Withdraw the address that waits for its link")
def withdraw_email(account: Account, db: DbSession) -> dict[str, Any]:
    profiles.withdraw_email_change(KontenStore(db), account.id)
    row = db.get(AccountRow, account.id)
    assert row is not None
    return account_view(row)


EmailToken = Annotated[str, Path(min_length=20, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")]


@router.get("/email/{token}", summary="Which address a confirmation link confirms (no sign-in needed)")
def email_link_state(token: EmailToken, request: Request, db: DbSession) -> dict[str, Any]:
    address_guard(request)
    try:
        change = profiles.email_change_state(KontenStore(db), token)
    except nexkonten.AccountError as exc:
        address_failed(request)
        raise fail(exc) from exc
    return {"email": change.address}


@router.post("/email/{token}", summary="Confirm a new address with the link sent there (no sign-in needed)")
def confirm_email_link(token: EmailToken, request: Request, db: DbSession) -> dict[str, Any]:
    address_guard(request)
    try:
        changed = profiles.confirm_email(KontenStore(db), token)
    except nexkonten.AccountError as exc:
        address_failed(request)
        raise fail(exc) from exc
    kontenpost.send_later(changed.notice)
    return {"email": changed.account.email, "confirmed": True}


@router.post("/me/whats-new/seen", summary="\"What's new\" of the running version is read or put away")
def whats_new_seen(viewer: Annotated[nexwasneu.Viewer, Depends(whats_new_viewer)], account: Account,
                   db: DbSession) -> dict[str, Any]:
    # The route of before stays with its answer; the shared module "What's new" stores the version (W10).
    nexwasneu.mark_seen(viewer)
    row = db.get(AccountRow, account.id)
    assert row is not None
    db.refresh(row)
    return account_view(row)


@router.put("/me/language", summary="The language of the own account; empty follows the browser")
def set_language(payload: LanguageIn, account: Account, db: DbSession) -> dict[str, Any]:
    row = db.get(AccountRow, account.id)
    assert row is not None
    row.language = check_language(payload.language)
    db.commit()
    return account_view(row)


@router.put("/me/new-sign-in-mail", summary="A notice when a browser signs in for the first time: on or off")
def set_new_sign_in_mail(payload: SwitchIn, account: Account, db: DbSession) -> dict[str, Any]:
    """The switch "Mail at a new sign-in" under Security; it is ``profile.notify_login`` of 0.12.0 (push and mail)."""
    row = db.get(AccountRow, account.id)
    assert row is not None
    row.profile = {**profile_of(row.profile), "notify_login": payload.on}
    db.commit()
    return account_view(row)


#: What a person may set for themselves, with the values allowed; the first one is the default.
PROFILE: dict[str, tuple[Any, ...]] = {
    #: The accent colour (sage, terracotta, plum, dusty rose, ink); each exists in a light and a dark form.
    "palette": ("salbei", "terrakotta", "pflaume", "altrosa", "tinte"),
    #: Light, dark, or as the system is set.
    "mode": ("system", "light", "dark"),
    #: How "Today" is laid out: one page, two columns, or like a chat.
    "layout": ("page", "columns", "chat"),
    #: A phone opens on the quick note.
    "quick_start": (True, False),
    #: How the journal shows the days: large cards like a blog, or a line per day grouped by month.
    "journal": ("blog", "timeline"),
    #: Where the time zone came from: the browser in use, or the person's own choice, which no browser overrides.
    "timezone_source": ("browser", "manual"),
    #: The AI for this person (Account, AI): off, no button to write a day up appears and the server refuses (403).
    "ai": (True, False),
    #: A push and a mail when the account signs in from a new device (``services/notices.py``).
    "notify_login": (True, False),
    #: Pages a week the person wants to write, 1 to 7 (``services/streaks.py``); 7 is every day.
    "goal": (7, 1, 2, 3, 4, 5, 6),
    #: Taking part in the family question (``services/family.py``); off from the start. Leaving takes the answers along.
    "family": (False, True),
    #: The quiet hint on "Today" that others take part in the family question; put away for good with false.
    "family_hint": (True, False),
    #: The mail "X shared a day with you" (module teilen 0.1.3, decision 8): on until the person switches it off under
    #: My account › Notifications; read by ``TeilenStore.share_mail``.
    "share_mail": (True, False),
    #: The photos of the own Immich suggested on "Today" and where a cover is chosen (``services/immich_days.py``);
    #: under My account › Connections beside the card "Immich". Before 0.15.0 a choice of the connection itself.
    "immich_suggest": (True, False),
}


def profile_of(stored: Any) -> dict[str, Any]:
    stored = stored if isinstance(stored, dict) else {}
    out = {
        key: stored[key] if stored.get(key) in allowed and type(stored.get(key)) is type(allowed[0]) else allowed[0]
        for key, allowed in PROFILE.items()
    }
    # The time zone the browser reported ("Europe/Berlin"): what "today" means for this person. Empty until then.
    out["timezone"] = stored.get("timezone") if diary.valid_time_zone(stored.get("timezone")) else ""
    # When and how to remind (``services/reminders.py``); changed with its own route.
    out["reminder"] = reminders.of(stored)
    # Whether and when the day before is written up in the morning on its own (``services/autowrite.py``).
    out["autowrite"] = autowrite.of(stored)
    # The day (server's zone) the person last left the family question; joined again that day, they take part from the
    # next one (``family_waits``, worked out anew each time, never taken from what is stored).
    left = stored.get("family_left")
    out["family_left"] = left if isinstance(left, str) and diary.DATE_PATTERN.match(left) else ""
    out["family_waits"] = family.waits(out)
    return out


@router.put("/me/preferences", summary="The own profile choices; only the values sent change")
def set_preferences(payload: dict[str, Any], account: Account, db: DbSession) -> dict[str, Any]:
    row = db.get(AccountRow, account.id)
    assert row is not None
    return apply_preferences(db, row, payload)


def apply_preferences(db: Any, row: AccountRow, payload: dict[str, Any]) -> dict[str, Any]:
    """The profile choices sent, checked against ``PROFILE``, onto the account; the profile as it stands then. The
    web's ``PUT /api/me/preferences`` and the app's ``PUT /api/app/1/me``."""
    current = profile_of(row.profile)
    # A zone the browser reports does not overrule one the person chose: the rest of the change still counts.
    if payload.get("timezone_source") == "browser" and current["timezone_source"] == "manual":
        payload = {key: value for key, value in payload.items() if key not in ("timezone", "timezone_source")}
    for key, value in payload.items():
        if key in ("reminder", "autowrite"):
            raise error("bad_preference", "This value is not one nexdiary offers.", 422, field=key)
        if key == "timezone":
            if not diary.valid_time_zone(value):
                raise error("bad_preference", "This value is not one nexdiary offers.", 422, field=key)
            current[key] = value
            continue
        allowed = PROFILE.get(key)
        if allowed is None or value not in allowed or type(value) is not type(allowed[0]):
            raise error("bad_preference", "This value is not one nexdiary offers.", 422, field=key)
        current[key] = value
    left = family.joined(row.profile) and not current["family"]
    if left:
        current["family_left"] = family.today()
    current["family_waits"] = family.waits(current)
    row.profile = current
    if left:
        # Whoever leaves the family question takes their answers along, in the same transaction.
        family.leave(db, row.id)
    db.commit()
    return current


@router.put("/me/reminder", summary="When and how to be reminded; only the values sent change")
def set_reminder(payload: dict[str, Any], account: Account, db: DbSession) -> dict[str, Any]:
    row = db.get(AccountRow, account.id)
    assert row is not None
    current = profile_of(row.profile)
    before = current["reminder"]
    after = reminders.check(before, payload)
    row.profile = {**current, "reminder": after}
    db.commit()
    reminders.after_saving(db, row, before, after, clock.now())
    return after


@router.put("/me/autowrite", summary="Have yesterday written up in the morning; only the values sent change")
def set_autowrite(payload: dict[str, Any], account: Account, db: DbSession) -> dict[str, Any]:
    """Off from the start. Switching it on asks for ``confirmed: true`` (the interface says where the notes go first)
    and needs the AI to be usable for this person and the operator's second bolt to be open."""
    row = db.get(AccountRow, account.id)
    assert row is not None
    current = profile_of(row.profile)
    before = current["autowrite"]
    after = autowrite.check(before, payload)
    if after["on"]:
        autowrite.may_switch_on(db, row, bool(current["ai"]))
    row.profile = {**current, "autowrite": after}
    db.commit()
    return after


# --- Accounts (operator) --------------------------------------------------------------------------------------------
#
# The list as the shared account module lays it out (konten 0.3.9, one row per account, the window "Manage" with its
# groups). What the operator may do, and what each act asks: ``MANAGE_CONFIRM`` of the module (the own password for
# all that changes or ends an account; "Sign out everywhere" only asked; the rights of the AI and of Immich at once).


class RoleIn(BaseModel):
    role: str = Field(max_length=16)
    #: The operator's own password once more (see ``confirm_operator``); empty for an account from a provider, which
    #: confirms by a fresh sign-in there.
    current_password: str = Field(default="", max_length=200)


class OperatorConfirmIn(BaseModel):
    current_password: str = Field(default="", max_length=200)


class NameIn(BaseModel):
    name: str = Field(max_length=64)
    current_password: str = Field(default="", max_length=200)


class DisplayNameIn(BaseModel):
    display_name: str = Field(max_length=200)
    current_password: str = Field(default="", max_length=200)


def _row(db: DbSession, account_id: int) -> AccountRow:
    row = db.get(AccountRow, account_id)
    if row is None:
        raise error("not_found", "No such account.", 404)
    return row


def _operator_confirmed(request: Request, db: DbSession, operator: AccountRow, password: str) -> bool:
    """The operator confirms with the own password (``confirm_operator``, counted at the brake); the module is told
    it is done (``actor_confirmed``)."""
    confirm_operator(request, db, operator, password)
    return True


def _duplicates(db: DbSession) -> set[str]:
    """Addresses more than one account has (0.12.0 allowed it): such a pair signs in by name only."""
    rows = db.execute(select(func.lower(AccountRow.email)).where(AccountRow.email != "")
                      .group_by(func.lower(AccountRow.email)).having(func.count() > 1))
    return {row[0] for row in rows}


@router.get("/accounts", summary="All accounts (never what is written in them)")
def list_accounts(request: Request, operator: OperatorAccount, db: DbSession) -> list[dict[str, Any]]:
    # Never what a person chose for themselves either: when they are reminded, their time zone, their looks.
    # The providers each account is linked to, as marks in the list.
    linked = linked_providers(db)
    doubles = _duplicates(db)
    store = KontenStore(db)
    out = []
    for row in db.scalars(select(AccountRow).order_by(AccountRow.created_at)):
        view = {key: value for key, value in account_view(row).items() if key != "profile"}
        out.append({
            **view,
            "locked": accounts.is_locked(row),
            "blocked": row.blocked_at is not None,
            "blocked_at": row.blocked_at.isoformat() if row.blocked_at else None,
            "has_password": has_password(row),
            "providers": linked.get(row.id, []),
            "email_duplicate": bool(row.email) and row.email.lower() in doubles,
            "pending_email": store._pending(row.id),
            "self": row.id == operator.id,
            # konten 1.1.0: deleted with the day it goes for good, the storage limit and what it uses.
            "deleted_at": row.deleted_at.isoformat() if row.deleted_at else None,
            "purge_at": manage.purge_at(row.deleted_at).isoformat() if row.deleted_at else None,
            "storage_limit": row.storage_limit,
            "storage_used": quota.used(db, row.id),
        })
    return out


class StorageLimitIn(BaseModel):
    #: Bytes; None: no limit.
    limit: int | None = Field(default=None, ge=0)
    current_password: str = Field(default="", max_length=200)


@router.put("/accounts/{account_id}/storage-limit", summary="What an account may keep (bytes; none for no limit)")
def set_storage_limit(
    account_id: int, payload: StorageLimitIn, request: Request, operator: OperatorAccount, db: DbSession,
) -> dict[str, Any]:
    """The shared module's storage limit per account (konten 1.1.0); it replaces the server's "GB per person". With
    the operator's password, on the own account too."""
    confirm_operator(request, db, operator, payload.current_password)
    row = _row(db, account_id)
    try:
        manage.set_storage_limit(KontenStore(db), account_id, payload.limit, actor_id=operator.id,
                                 actor_confirmed=True)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    db.refresh(row)
    logger.warning("Storage limit set name=%s limit=%s by=%s", row.name, row.storage_limit, operator.name)
    return {"storage_limit": row.storage_limit, "storage_used": quota.used(db, row.id)}


@router.get("/accounts/{account_id}/remove-counts", summary="What deleting an account takes: how many pages and photos")
def remove_counts(account_id: int, _operator: OperatorAccount, db: DbSession) -> dict[str, int]:
    """Only numbers, never what is in them: the operator never sees a diary."""
    _row(db, account_id)
    pages = db.scalar(select(func.count()).select_from(DayRow).where(DayRow.user_id == account_id)) or 0
    pictures = db.scalar(select(func.count()).select_from(Photo).where(Photo.user_id == account_id)) or 0
    return {"pages": int(pages), "photos": int(pictures)}


@router.delete("/accounts/{account_id}", status_code=204, summary="Delete an account (30 days to bring it back)")
def delete_account(
    account_id: int, payload: OperatorConfirmIn, request: Request, operator: OperatorAccount, db: DbSession,
) -> None:
    """Through the shared module (``manage.remove``, konten 1.1.0): the account is gone for everybody at once and shut
    out, its pages and photos stay for 30 days, in which the operator brings it back; then everything that belongs to
    it goes for good (``manage.purge_due`` in the hourly round). Its name stays reserved for good."""
    confirm_operator(request, db, operator, payload.current_password)
    row = _row(db, account_id)
    try:
        manage.remove(KontenStore(db), account_id, actor_id=operator.id, actor_confirmed=True)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    logger.warning("Account deleted name=%s by=%s days=%s", row.name, operator.name, manage.DELETE_DAYS)


@router.post("/accounts/{account_id}/restore", summary="Bring a deleted account back within its 30 days")
def restore_account(
    account_id: int, payload: OperatorConfirmIn, request: Request, operator: OperatorAccount, db: DbSession,
) -> dict[str, Any]:
    confirm_operator(request, db, operator, payload.current_password)
    row = _row(db, account_id)
    try:
        manage.restore(KontenStore(db), account_id, actor_id=operator.id, actor_confirmed=True)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    db.refresh(row)
    logger.warning("Account brought back name=%s by=%s", row.name, operator.name)
    return account_view(row)


@router.post("/accounts/{account_id}/sign-out", status_code=204, summary="End every session of an account")
def sign_out_account(account_id: int, operator: OperatorAccount, db: DbSession) -> None:
    """Asked in the page, no password (``MANAGE_CONFIRM``: ``ask``); never the own account (the own browser would go
    too: "Sign out everywhere else" under Security is that)."""
    if account_id == operator.id:
        raise error("use_account_page", "Sign your own other devices out under Security.", 409)
    row = _row(db, account_id)
    konten_sessions.sign_out_everywhere(KontenStore(db), row.id)
    db.commit()
    logger.warning("All sessions ended name=%s by=%s", row.name, operator.name)


@router.post("/accounts/{account_id}/block", status_code=204, summary="Block an account (its sessions end)")
def block_account(
    account_id: int, payload: OperatorConfirmIn, request: Request, operator: OperatorAccount, db: DbSession,
) -> None:
    """Blocked, the account gets in nowhere: its sessions end, its tokens stop working, its known browsers are known
    no more."""
    confirm_operator(request, db, operator, payload.current_password)
    row = _row(db, account_id)
    try:
        manage.block(KontenStore(db), account_id, actor_id=operator.id, actor_confirmed=True)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    logger.warning("Account blocked name=%s by=%s", row.name, operator.name)


@router.post("/accounts/{account_id}/unblock", status_code=204, summary="Let a blocked account in again")
def unblock_account(
    account_id: int, payload: OperatorConfirmIn, request: Request, operator: OperatorAccount, db: DbSession,
) -> None:
    confirm_operator(request, db, operator, payload.current_password)
    row = _row(db, account_id)
    try:
        manage.unblock(KontenStore(db), account_id, actor_id=operator.id, actor_confirmed=True)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    logger.warning("Account unblocked name=%s by=%s", row.name, operator.name)


@router.put("/accounts/{account_id}/name", summary="Give an account another username (operator)")
def rename_account(
    account_id: int, payload: NameIn, request: Request, operator: OperatorAccount, db: DbSession,
) -> dict[str, Any]:
    """Through the shared module (``profiles.change_username``): the old name stays reserved for the account; the
    account hears of it by mail where its address counts. Nothing of the diary moves."""
    _row(db, account_id)
    confirmed = _operator_confirmed(request, db, operator, payload.current_password)
    try:
        notice = profiles.change_username(KontenStore(db), account_id, payload.name, actor_id=operator.id,
                                          actor_confirmed=confirmed)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    kontenpost.send_later(notice)
    row = _row(db, account_id)
    db.refresh(row)
    logger.warning("Username changed by the operator account_id=%s by=%s", account_id, operator.name)
    return account_view(row)


@router.put("/accounts/{account_id}/display-name", summary="Give an account another display name (operator)")
def rename_display(
    account_id: int, payload: DisplayNameIn, request: Request, operator: OperatorAccount, db: DbSession,
) -> dict[str, Any]:
    _row(db, account_id)
    shown = check_display_name(payload.display_name)
    confirmed = _operator_confirmed(request, db, operator, payload.current_password)
    try:
        profiles.change_display_name(KontenStore(db), account_id, shown, actor_id=operator.id,
                                     actor_confirmed=confirmed)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    row = _row(db, account_id)
    db.refresh(row)
    return account_view(row)


@router.delete("/accounts/{account_id}/email", summary="Take an account's address away (operator; never set one)")
def remove_account_email(
    account_id: int, payload: OperatorConfirmIn, request: Request, operator: OperatorAccount, db: DbSession,
) -> dict[str, Any]:
    _row(db, account_id)
    confirmed = _operator_confirmed(request, db, operator, payload.current_password)
    try:
        changed = profiles.remove_email(KontenStore(db), account_id, actor_id=operator.id, actor_confirmed=confirmed,
                                        mail=kontenpost.can_mail(db))
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    kontenpost.send_later(changed.notice)
    row = _row(db, account_id)
    db.refresh(row)
    logger.warning("Address removed by the operator account_id=%s by=%s", account_id, operator.name)
    return account_view(row)


class PermissionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ai_allowed: StrictBool | None = None
    immich_allowed: StrictBool | None = None


@router.put("/accounts/{account_id}/permissions", summary="Allow an account the AI and Immich, or take them away")
def set_permissions(
    account_id: int, payload: PermissionsIn, operator: OperatorAccount, db: DbSession,
) -> dict[str, Any]:
    """Both are on for every account until the operator takes one away; only the fields sent change. They come on top
    of the operator's switches for the whole server (and, for the AI, the person's own switch). Taking them away stops
    the next request at once; nothing the person kept is touched."""
    row = _row(db, account_id)
    changes: dict[str, bool] = {key: value for key, value in payload.model_dump().items() if value is not None}
    if changes:
        store = KontenStore(db)
        for key, value in changes.items():
            right = {"ai_allowed": "ai", "immich_allowed": "immich"}[key]
            try:
                manage.set_right(store, account_id, right, value, actor_id=operator.id)
            except nexkonten.AccountError as exc:
                raise fail(exc) from exc
        db.refresh(row)
        logger.warning("Permissions changed name=%s %s by=%s", row.name,
                       " ".join(f"{key}={'yes' if value else 'no'}" for key, value in sorted(changes.items())),
                       operator.name)
    return {key: bool(getattr(row, key)) for key in ("ai_allowed", "immich_allowed")}


@router.put("/accounts/{account_id}/role", summary="Make an account operator or member")
def set_role(
    account_id: int, payload: RoleIn, request: Request, operator: OperatorAccount, db: DbSession,
) -> dict[str, Any]:
    confirm_operator(request, db, operator, payload.current_password)
    if payload.role not in ROLES:
        raise error("invalid_role", "Unknown role.", 422)
    row = _row(db, account_id)
    try:
        manage.set_role(KontenStore(db), account_id, payload.role == OPERATOR, actor_id=operator.id,
                        actor_confirmed=True)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    db.refresh(row)
    logger.warning("Role changed name=%s role=%s by=%s", row.name, payload.role, operator.name)
    return account_view(row)
