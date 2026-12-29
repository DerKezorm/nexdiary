"""The second factor: enrol, confirm, turn off, new recovery codes, the code step of a sign-in, the operator's reset.

The work is the shared account module's (``nexkonten.factor``: the seed waits sealed in the database while it is set
up, codes after RFC 6238, recovery codes, the operator's reset with the passkeys and the devices); the routes and
their fields are nexdiary's of 0.12.0.

The password step of a sign-in lives in ``routers/auth.py``; when the account has a second factor it answers
``{"second_factor": true}`` and leaves a short-lived cookie. The code step here turns that into the session.

Right after signing in, a session that may only set up the second factor (``STAGE_SETUP``) enrols without giving the
password again: it was given a moment ago. Confirming the code moves that session on to ``STAGE_CODES``, where it shows
the recovery codes and waits for "I have kept them" (``/api/auth/setup/done``). From the account page a full session
enrols with the password. An account without one sets up no authenticator (``oidc_account``, konten 1.4.0): its
provider checks the second factor; one from before it turns off after a fresh sign-in there.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Path, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import update

from ..deps import (
    Account,
    DbSession,
    OperatorAccount,
    confirm_operator,
    confirmed_without_password,
    has_password,
    session_of,
)
from ..errors import error
from ..models import STAGE_CODES, STAGE_SETUP, AuthSession
from ..models import Account as AccountRow
from ..security import SESSION_COOKIE, hash_token
from ..services import accounts, notices, totp
from ..services.konten_store import KontenStore
from ..vendor import nexkonten
from ..vendor.nexkonten import factor
from ..vendor.nexkonten import login as konten_login
from .auth import PENDING_COOKIE, OperatorConfirmIn, account_view, browser_mark, fail, sign_in

logger = logging.getLogger("nexdiary.auth")

router = APIRouter(prefix="/api", tags=["second factor"])


class PasswordIn(BaseModel):
    password: str = Field(default="", max_length=200)


class ConfirmIn(BaseModel):
    code: str = Field(max_length=32)
    #: The password, from the account page; not asked right after signing in.
    password: str = Field(default="", max_length=200)


class CodeIn(BaseModel):
    code: str = Field(max_length=32)
    #: "Stay signed in on this device", as ticked at this step; left out keeps what the first step said.
    remember: bool | None = None


class ResetIn(OperatorConfirmIn):
    #: "Remove the passkeys too" and "Disconnect the devices too" (the module's dialog; ticked from the start).
    remove_passkeys: bool = True
    disconnect_devices: bool = True


def _row(db: DbSession, account: AccountRow) -> AccountRow:
    row = db.get(AccountRow, account.id)
    if row is None:
        raise error("sign_in_required", "Sign in first.", 401)
    return row


def _clear_pending_cookie(response: Response) -> None:
    response.delete_cookie(PENDING_COOKIE, path="/api/auth")


def _with_password(row: AccountRow) -> None:
    """No authenticator for an account without a password (konten 1.4.0, the same in every app): its provider checks
    the second factor. One it has from before it turns off after a fresh sign-in there (``disable``)."""
    if not has_password(row):
        raise error("oidc_account", "This account signs in through OIDC.", 409)


def enrolled(request: Request, db: DbSession, row: AccountRow, made: list[str] | None = None) -> list[str] | None:
    """After a new second factor: the recovery codes when this was the account's first (or it had none left; ``made``
    when the module made them already), and a session that was setting up moves on to showing them. Gives the codes,
    or None when the old ones stay."""
    codes = made or None
    db.refresh(row)
    if codes is None and (not totp.load_recovery(row.totp_recovery) or session_of(request).stage == STAGE_SETUP):
        codes = totp.generate_recovery_codes()
        row.totp_recovery = totp.recovery_hashes(codes)
    db.commit()
    if session_of(request).stage == STAGE_SETUP:
        db.execute(
            update(AuthSession)
            .where(AuthSession.token_hash == hash_token(request.cookies.get(SESSION_COOKIE) or ""),
                   AuthSession.stage == STAGE_SETUP)
            .values(stage=STAGE_CODES)
        )
        db.commit()
    return codes


# --- Enrolment --------------------------------------------------------------------------------------------------------


def _enrolment_view(enrolment: factor.Enrolment) -> dict[str, Any]:
    return {"secret": enrolment.seed, "uri": enrolment.uri, "qr_svg": totp.qr_svg(enrolment.uri),
            "expires_at": enrolment.expires_at.isoformat() if enrolment.expires_at else None}


@router.post("/auth/totp/begin", summary="Start enrolling an authenticator app; the seed is shown once")
def begin(account: Account, db: DbSession) -> dict[str, Any]:
    """The seed waits ten minutes for its first code, sealed in the database (a restart in between loses nothing).
    Replacing an authenticator that is set up already is asked at the confirmation (the password). An account without
    a password sets none up (``oidc_account``)."""
    _with_password(_row(db, account))
    try:
        enrolment = factor.begin_totp(KontenStore(db), account.id, issuer=totp.ISSUER)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    return _enrolment_view(enrolment)


@router.get("/auth/totp/setup", summary="The authenticator that waits for its first code, once more (or nothing)")
def pending_setup(account: Account, db: DbSession) -> dict[str, Any] | None:
    held = factor.pending_setup(KontenStore(db), account.id, issuer=totp.ISSUER)
    return _enrolment_view(held) if held is not None else None


@router.post("/auth/totp/confirm", summary="Finish enrolling: a code from the app (and the password, later on)")
def confirm(payload: ConfirmIn, request: Request, account: Account, db: DbSession) -> dict[str, Any]:
    row = _row(db, account)
    _with_password(row)
    try:
        # Right after the sign-in, a session that sets up the second factor gave the password a moment ago.
        done = factor.confirm_totp(KontenStore(db), row.id, payload.code, password=payload.password,
                                   actor_confirmed=session_of(request).stage == STAGE_SETUP)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    codes = enrolled(request, db, row, done.codes)
    logger.info("Second factor turned on name=%s", row.name)
    return {"recovery_codes": codes, "account": account_view(row)}


@router.post("/auth/totp/disable", summary="Turn the code from the app off; needs the password")
def disable(payload: PasswordIn, request: Request, account: Account, db: DbSession) -> dict[str, Any]:
    """An account without a password that has an app from before turns it off after a fresh sign-in at its provider
    (konten 1.4.0); it sets none up."""
    row = _row(db, account)
    if not row.totp_secret_enc:
        raise error("totp_not_enabled", "The second factor is not on.", 409)
    try:
        factor.disable_totp(KontenStore(db), row.id, password=payload.password,
                            actor_confirmed=confirmed_without_password(request, db, row))
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    totp.forget_account(row.id)
    db.refresh(row)
    logger.info("Second factor turned off name=%s", row.name)
    return account_view(row)


@router.post("/auth/totp/recovery", summary="New recovery codes; the old ones stop working")
def new_recovery_codes(payload: PasswordIn, request: Request, account: Account, db: DbSession) -> dict[str, Any]:
    """With any second factor, a passkey alone too (``factor.new_codes``; without one ``totp_not_enabled``): confirmed
    with the password, an account without one by a fresh sign-in at its provider (konten 1.4.0)."""
    row = _row(db, account)
    try:
        codes = factor.new_codes(KontenStore(db), row.id, password=payload.password,
                                 actor_confirmed=confirmed_without_password(request, db, row))
    except nexkonten.AccountError as exc:
        if exc.code == "factor_missing":
            raise error("totp_not_enabled", "The second factor is not on.", 409) from exc
        raise fail(exc) from exc
    db.refresh(row)
    logger.info("Recovery codes renewed name=%s", row.name)
    return {"recovery_codes": codes, "account": account_view(row)}


# --- The operator's reset ---------------------------------------------------------------------------------------------


@router.get("/accounts/{account_id}/totp/reset", summary="Operator: what a reset of the second factor would take")
def reset_overview(account_id: Annotated[int, Path(ge=1)], operator: OperatorAccount, db: DbSession) -> dict[str, Any]:
    try:
        overview = factor.reset_overview(KontenStore(db), account_id, actor_id=operator.id)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    return {
        "authenticator": overview.authenticator,
        "recovery_codes": overview.recovery_codes,
        "passkeys": [
            {"uid": key.uid, "name": key.name, "created_at": key.created_at.isoformat(),
             "last_used_at": key.last_used_at.isoformat() if key.last_used_at else None}
            for key in overview.passkeys
        ],
        "devices": len(overview.devices),
        "parts": list(overview.parts),
    }


@router.post("/accounts/{account_id}/totp/reset", summary="Operator: take the second factor of a locked-out account")
def operator_reset(
    account_id: Annotated[int, Path(ge=1)],
    payload: ResetIn,
    request: Request,
    operator: OperatorAccount,
    db: DbSession,
) -> dict[str, Any]:
    """A reset is what happens after a lost phone or a suspected intruder: the authenticator, the recovery codes and
    (ticked from the start) the passkeys go, every session of the account ends; the person hears of it by push and
    by mail, and sets the second factor up again at the next sign-in where the operator asks for one."""
    confirm_operator(request, db, operator, payload.current_password)
    if account_id == operator.id:
        raise error("use_disable", "Turn your own second factor off on your account page, with your password.", 409)
    row = db.get(AccountRow, account_id)
    if row is None:
        raise error("not_found", "No such account.", 404)
    if not totp.has_second_factor(db, row):
        raise error("totp_not_enabled", "The second factor is not on.", 409)
    try:
        factor.operator_reset(KontenStore(db), row.id, actor_id=operator.id, actor_confirmed=True,
                              disconnect_devices=payload.disconnect_devices, remove_passkeys=payload.remove_passkeys)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    totp.forget_account(row.id)
    db.refresh(row)
    # The push to the person's devices and the mail of the shared post module (``notices.factor_reset``).
    notices.factor_reset(row, operator.display_name or operator.name)
    logger.warning("Second factor reset by the operator name=%s by=%s, all sessions ended", row.name, operator.name)
    return account_view(row)


# --- The code step of a sign-in ---------------------------------------------------------------------------------------


def _expired(
    response: Response, token: str | None, text: str = "Start again with your password.",
    code: str = "second_factor_expired",
) -> Exception:
    if token:
        totp.finish_pending(token)
    _clear_pending_cookie(response)
    return error(code, text, 401)


@router.post("/auth/login/totp", summary="Second step of the sign-in: the code from the app or a recovery code")
def login_code(payload: CodeIn, request: Request, response: Response, db: DbSession) -> dict[str, Any]:
    token = request.cookies.get(PENDING_COOKIE)
    pending = totp.get_pending(token)
    if token is None or pending is None:
        raise _expired(response, None)
    row = db.get(AccountRow, pending.account_id)
    if row is None or not totp.has_second_factor(db, row) or row.out:
        raise _expired(response, token)
    if row.totp_secret_enc and KontenStore(db).totp_seed(row.id) is None:
        # A different secret.key than the one that sealed the seed. Failing closed is the only safe answer; the
        # operator resets the second factor and the person enrols again.
        raise _expired(response, token, "The second factor cannot be checked on this installation. Ask the "
                       "operator to reset it.", "second_factor_unavailable")
    # A browser that signed in as this account before is not kept out by a lock that strangers caused, here as at the
    # password step. What holds for it all the same: five codes per sign-in and the brake at the account's codes.
    known_device = bool(browser_mark(db, request, row.id))
    if accounts.is_locked(row) and not known_device:
        # Wrong codes count against the account like wrong passwords, whatever address they come from.
        totp.finish_pending(token)
        _clear_pending_cookie(response)
        raise error("account_locked", "Too many failed sign-ins. Try again later.", 429)
    try:
        method = factor.check_code(KontenStore(db), row.id, payload.code)
    except nexkonten.AccountError as exc:
        if exc.code == "too_many_attempts":
            raise fail(exc) from exc
        db.refresh(row)
        if not known_device:
            # Failures of a browser the account knows do not count towards the lock (as at the password step).
            accounts.note_failure(db, row)
        still_pending = totp.fail_pending(token) and (known_device or not accounts.is_locked(row))
        logger.warning("Second factor failed name=%s", row.name)
        if not still_pending:
            raise _expired(response, token, "Too many wrong codes. Start again with your password.") from exc
        raise error("totp_code_wrong", "The code is not right.", 401) from exc
    if totp.finish_pending(token) is None:
        # Another request with this sign-in finished it a moment ago.
        raise _expired(response, None)
    _clear_pending_cookie(response)
    db.refresh(row)
    konten_login.succeeded(KontenStore(db), row.id)
    db.commit()
    db.refresh(row)
    if method == "recovery":
        logger.warning("Recovery code used name=%s left=%s", row.name, len(totp.load_recovery(row.totp_recovery)))
    else:
        logger.info("Second factor passed name=%s", row.name)
    remember = pending.remember if payload.remember is None else payload.remember
    return sign_in(db, request, response, row, remember=remember)


@router.post("/auth/login/totp/cancel", status_code=204, summary="Give up the second step and start over")
def cancel_code(request: Request, response: Response) -> None:
    token = request.cookies.get(PENDING_COOKIE)
    if token:
        totp.finish_pending(token)
    _clear_pending_cookie(response)
