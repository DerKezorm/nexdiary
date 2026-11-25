"""Passkeys: list, add and remove the own (Account, Security), sign in with one, and confirm an act with one.

The work is the shared account module's (``nexkonten.passkeys``: challenge, check, counter, the operator's switch
"Passkeys allowed"); here are nexdiary's ways to it, with the paths of 0.12.0. A passkey signs in on its own, without
password and code: the device checked finger, face or PIN, and the key is bound to nexdiary's address. Adding one
needs the password (or a fresh sign-in at the provider for an account without one; right after signing in, the
session that sets up the second factor); removing one needs the password too.

Confirming an act with an own passkey (saving the master key) stays nexdiary's own (``services/passkeys.py``).
"""

from __future__ import annotations

import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Path, Request, Response
from pydantic import BaseModel, Field
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

from ..deps import (
    Account,
    DbSession,
    address_failed,
    address_guard,
    client_ip,
    confirm_self,
    confirmed_without_password,
    session_of,
)
from ..errors import error
from ..models import STAGE_SETUP
from ..models import Account as AccountRow
from ..services import accounts, settings_service, totp
from ..services import passkeys as own_passkeys
from ..services.konten_store import KontenStore
from ..vendor import nexkonten
from ..vendor.nexkonten import login as konten_login
from ..vendor.nexkonten import passkeys
from .auth import PENDING_COOKIE, account_view, browser_mark, fail, secure_cookie, sign_in
from .totp import enrolled

logger = logging.getLogger("nexdiary.auth")

router = APIRouter(prefix="/api", tags=["passkeys"])

#: The cookie that binds a passkey sign-in's challenge to the browser that asked for it.
CHALLENGE_COOKIE = "nexdiary_pk"
#: The cookie that binds the adding of a passkey to the browser that began it.
ADD_COOKIE = "nexdiary_pk_add"
#: The browser's answer, as JSON. A real one is a few kilobytes; nothing near this.
CREDENTIAL_MAX = 16 * 1024


def _credential(value: dict[str, Any]) -> dict[str, Any]:
    if len(json.dumps(value)) > CREDENTIAL_MAX:
        raise error("passkey_invalid", "The browser's answer did not check out.", 422)
    return value


class BeginIn(BaseModel):
    #: The own password (an account without one: a fresh sign-in at its provider; right after signing in: nothing).
    password: str = Field(default="", max_length=200)


class AddIn(BaseModel):
    name: str = Field(default="", max_length=200)
    #: The password, when it did not come with ``begin`` (the way of 0.12.0).
    password: str = Field(default="", max_length=200)
    #: The browser's ``PublicKeyCredential`` as JSON; checked by py_webauthn.
    credential: dict[str, Any]
    #: The token ``begin`` gave; the cookie of the same browser stands in when it is missing.
    token: str = Field(default="", max_length=200)


class PasswordIn(BaseModel):
    password: str = Field(default="", max_length=200)


class AnswerIn(BaseModel):
    credential: dict[str, Any]
    remember: bool = True


Uid = Annotated[str, Path(min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")]


def _party(request: Request, db: DbSession) -> passkeys.Party:
    base = settings_service.public_url(db) or str(request.base_url).rstrip("/")
    try:
        # A page on localhost gets exactly its host and port; a request without ``Origin`` counts by its own address.
        return passkeys.party(base, origin=request.headers.get("origin", ""), request_url=str(request.url))
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc


def _view(key: Any) -> dict[str, Any]:
    """The module's view and the fields of 0.12.0 (``id``, the first letters of the credential)."""
    return {**passkeys.view(key), "id": key.uid, "credential": bytes_to_base64url(key.credential_id)[:8]}


@router.get("/auth/passkeys", summary="The own passkeys")
def listing(account: Account, db: DbSession) -> list[dict[str, Any]]:
    return [_view(key) for key in KontenStore(db).passkeys_of(account.id)]


#: Additions confirmed at their beginning (the password came with ``begin``): the answer needs none then. Tokens of
#: the module live five minutes; a few hundred at most.
_confirmed: dict[str, int] = {}
_CONFIRMED_MAX = 500


# The options go out as the JSON text the browser's ``PublicKeyCredential.parseCreationOptionsFromJSON`` reads, as in
# 0.12.0 (a string, not an object).


@router.post("/auth/passkeys/begin", summary="Start adding a passkey; the password here or with the answer")
def begin(request: Request, response: Response, account: Account, db: DbSession,
          payload: BeginIn | None = None) -> dict[str, Any]:
    """The password comes here (the pages of the shared account module) or, as with 0.12.0, with the browser's
    answer (``POST /api/auth/passkeys``): nothing is stored before it was checked."""
    row = db.get(AccountRow, account.id)
    assert row is not None
    typed = payload.password if payload else ""
    confirmed = session_of(request).stage == STAGE_SETUP or confirmed_without_password(request, row)
    try:
        token, options = passkeys.begin_register(KontenStore(db), row.id, _party(request, db), app_name="nexdiary",
                                                 password=typed, actor_confirmed=confirmed or not typed)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    if confirmed or typed:
        if len(_confirmed) >= _CONFIRMED_MAX:
            _confirmed.pop(next(iter(_confirmed)))
        _confirmed[token] = row.id
    response.set_cookie(ADD_COOKIE, token, max_age=passkeys.CHALLENGE_SECONDS, httponly=True, samesite="strict",
                        secure=secure_cookie(request), path="/api/auth/passkeys")
    return {"options": options, "token": token}


@router.post("/auth/passkeys", status_code=201, summary="Finish adding a passkey: the browser's answer")
def add(payload: AddIn, request: Request, response: Response, account: Account, db: DbSession) -> dict[str, Any]:
    row = db.get(AccountRow, account.id)
    assert row is not None
    token = payload.token or request.cookies.get(ADD_COOKIE, "")
    if _confirmed.pop(token, None) != row.id and session_of(request).stage != STAGE_SETUP:
        # Begun without the password (a page of 0.12.0): it comes with the answer, counted like a sign-in.
        confirm_self(request, db, row, payload.password)
    response.delete_cookie(ADD_COOKIE, path="/api/auth/passkeys")
    try:
        made = passkeys.finish_register(KontenStore(db), row.id, token, _credential(payload.credential),
                                        _party(request, db), name=payload.name)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    codes = enrolled(request, db, row)
    logger.info("Passkey added name=%s", row.name)
    return {"passkey": _view(made), "recovery_codes": codes, "account": account_view(row)}


@router.post("/auth/passkeys/{uid}/remove", summary="Remove an own passkey; needs the password")
def remove(uid: Uid, payload: PasswordIn, request: Request, account: Account, db: DbSession) -> dict[str, Any]:
    row = db.get(AccountRow, account.id)
    assert row is not None
    try:
        gone = passkeys.remove(KontenStore(db), row.id, uid, password=payload.password,
                               actor_confirmed=confirmed_without_password(request, row))
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    if not gone:
        raise error("not_found", "No such passkey.", 404)
    db.refresh(row)
    if not totp.has_second_factor(db, row):
        # The last factor went; recovery codes for nothing would only be a way around it.
        row.totp_recovery = ""
        db.commit()
    logger.info("Passkey removed name=%s", row.name)
    return account_view(row)


# --- Signing in with a passkey ----------------------------------------------------------------------------------------


@router.post("/auth/passkey/begin", summary="Sign in with a passkey: the browser gets a challenge (no sign-in needed)")
def sign_in_begin(request: Request, response: Response, db: DbSession) -> dict[str, Any]:
    """Open challenges never lock anybody out: at most 20 per sender, then that sender's oldest goes (the module). A
    sender whose failures of any kind rest (``deps.address_guard``) gets none."""
    address_guard(request)
    try:
        token, options = passkeys.begin_sign_in(KontenStore(db), _party(request, db), sender=client_ip(request))
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    response.set_cookie(CHALLENGE_COOKIE, token, max_age=passkeys.CHALLENGE_SECONDS, httponly=True, samesite="strict",
                        secure=secure_cookie(request), path="/api/auth/passkey")
    return {"options": options}


@router.post("/auth/passkey", summary="Sign in with a passkey: the browser's signed answer")
def sign_in_finish(payload: AnswerIn, request: Request, response: Response, db: DbSession) -> dict[str, Any]:
    """A passkey is both factors. Answering a sign-in that waits for its code (the cookie of the password step), it
    must be a passkey of that very account. A locked account answers like an unknown passkey, except to a browser
    that signed in as it before."""
    address_guard(request)
    token = request.cookies.get(CHALLENGE_COOKIE, "")
    response.delete_cookie(CHALLENGE_COOKIE, path="/api/auth/passkey")
    store = KontenStore(db)
    credential = _credential(payload.credential)
    try:
        konto = passkeys.finish_sign_in(store, token, credential, _party(request, db))
    except nexkonten.AccountError as exc:
        if exc.code not in ("passkey_invalid", "passkey_expired"):
            raise fail(exc) from exc
        if exc.code == "passkey_invalid":
            # A failed passkey counts like a wrong password: for the sender, and against the account it names
            # (not from a browser that signed in as it before), as in 0.12.0.
            address_failed(request)
            owner = _owner_of(db, credential)
            if owner is not None and not browser_mark(db, request, owner.id):
                accounts.note_failure(db, owner)
        raise error("passkey_refused", "The passkey was not accepted.", 401) from exc
    row = db.get(AccountRow, int(konto.id))
    assert row is not None
    known = bool(browser_mark(db, request, row.id))
    if accounts.is_locked(row) and not known:
        logger.warning("Passkey sign-in refused, account locked")
        raise error("passkey_refused", "The passkey was not accepted.", 401)
    remember = payload.remember
    pending_token = request.cookies.get(PENDING_COOKIE)
    pending = totp.get_pending(pending_token) if pending_token else None
    if pending is not None:
        if pending.account_id != row.id:
            raise error("passkey_refused", "The passkey was not accepted.", 401)
        remember = pending.remember
    if pending_token:
        totp.finish_pending(pending_token)
        response.delete_cookie(PENDING_COOKIE, path="/api/auth")
    konten_login.succeeded(store, row.id)
    db.refresh(row)
    logger.info("Signed in with a passkey name=%s", row.name)
    return sign_in(db, request, response, row, remember=remember)


def _owner_of(db: DbSession, credential: dict[str, Any]) -> AccountRow | None:
    """The account a refused answer names by its credential, None for an unknown one."""
    raw = credential.get("rawId") or credential.get("id")
    if not isinstance(raw, str) or len(raw) > 1400:
        return None
    try:
        found = KontenStore(db).find_passkey(base64url_to_bytes(raw))
    except ValueError:
        return None
    return db.get(AccountRow, int(found.account_id)) if found is not None else None


# --- Confirming an act with an own passkey (instead of a code) --------------------------------------------------------


@router.post("/auth/passkeys/confirm/begin", summary="A challenge for one of the own passkeys, to confirm an act")
def confirm_begin(request: Request, account: Account, db: DbSession) -> dict[str, Any]:
    try:
        return {"options": own_passkeys.begin_confirm(db, account, session_of(request).uid)}
    except own_passkeys.PasskeyError as exc:
        raise error(exc.code, exc.message, exc.status) from exc
