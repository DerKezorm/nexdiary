"""A new password by a link: the operator sends one, or a person asks for one ("Forgot your password?").

The work is the shared account module's (``nexkonten.resets``): the link holds a random token of which only the
SHA-256 is kept, it works once, one open link per account; a link the person asked for holds one hour, one the
operator made 1, 7 or 30 days (one by default). Using it sets the password, ends the browser sessions and the
sign-ins waiting for their code; API tokens, passkeys and the devices for web push stay, and the next sign-in lists
them ("These devices still have access"). The second factor stays. The data key of the diary is wrapped with the
master key, never with the password: a new password costs no page.

The operator has no way to set a password. The page of the link takes the new one from the person themselves.
"""

from __future__ import annotations

import logging
import threading
from typing import Annotated, Any

from fastapi import APIRouter, Path, Request
from pydantic import BaseModel, Field

from ..deps import DbSession, OperatorAccount, address_failed, address_guard, client_ip, confirm_operator
from ..errors import error
from ..security import MIN_PASSWORD
from ..services import kontenpost, mailer, notices, settings_service
from ..services.konten_store import KontenStore, own_store
from ..vendor import nexkonten
from ..vendor.nexkonten import resets
from .auth import OperatorConfirmIn, check_confirm, fail

logger = logging.getLogger("nexdiary.auth")

router = APIRouter(prefix="/api", tags=["password reset"])

Token = Annotated[str, Path(min_length=20, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]


class ForgotIn(BaseModel):
    #: "Username or email".
    name: str = Field(max_length=255)


class NewPasswordIn(BaseModel):
    password: str = Field(max_length=200)
    #: The new password typed a second time; checked when given.
    password_confirm: str | None = Field(default=None, max_length=200)


class LinkIn(OperatorConfirmIn):
    #: How long the link holds: 1, 7 or 30 days (one by default).
    days: int = resets.OPERATOR_DAYS_DEFAULT
    #: By mail where it can go; False shows it once, for the operator to pass on.
    send: bool = True


def available(db: DbSession) -> bool:
    """"Forgot your password?" is offered: mail works, the public address is known (the link comes from nothing
    else) and signing in with a password is on."""
    return bool(kontenpost.can_mail(db) and settings_service.get(db, "password_login"))


# --- A person asks for a link ----------------------------------------------------------------------------------------


#: Tests may run the work in a thread instead of the pool of notices (it answers the same).
FORGOT_IN_THREAD = False


def _later(job: Any) -> None:
    if FORGOT_IN_THREAD:
        threading.Thread(target=job, name="nexdiary-forgot", daemon=True).start()
    else:
        notices.later(job)


def _send(mail: nexkonten.Mail) -> None:
    """The link at once, through ``mailer._send`` (the one place that speaks SMTP): a mail that does not go out
    takes its link with it (it raises, the module drops the link), so nothing waits in the outbox."""
    from ..db import SessionLocal

    with SessionLocal() as db:
        kontenpost.send_now(db, mail, keep=False)


@router.post("/auth/forgot", status_code=202, summary="Ask for a link to set a new password (no sign-in needed)")
def forgot(payload: ForgotIn, request: Request, db: DbSession) -> dict[str, bool]:
    """The answer is the same whether the account exists or not, and so is the time it takes: the search, the link
    and the mail run after the answer (``resets.forgot_in_background``), and only to the address that counts. By
    username the link reaches the account's own address even when another account has it too; an address two
    accounts share finds nobody. The requests of one sender count at the module's brake (``forgot:<sender>``, ten
    free), the account in the worker (``mail:<id>``)."""
    if not available(db):
        raise error("reset_off", "Asking for a link is not set up on this server.", 409)
    sender = client_ip(request)
    try:
        resets.forgot_in_background(payload.name, open_store=own_store, send=_send, later=_later, sender=sender)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    return {"ok": True}


# --- Using a link ----------------------------------------------------------------------------------------------------


def _password_login(db: DbSession) -> bool:
    return bool(settings_service.get(db, "password_login"))


@router.get("/reset/{token}", summary="Whether a link to set a new password holds (no sign-in needed)")
def reset_state(token: Token, request: Request, db: DbSession) -> dict[str, Any]:
    """A link that does not hold counts as a failure of the address: these links are no way to guess at."""
    address_guard(request)
    try:
        account = resets.reset_state(KontenStore(db), token, password_login=_password_login(db))
    except nexkonten.AccountError as exc:
        address_failed(request)
        raise fail(exc) from exc
    return {"name": account.username, "display_name": account.display_name, "min_password": MIN_PASSWORD}


@router.post("/reset/{token}", status_code=204, summary="Set the new password; every browser session ends")
def reset_password(token: Token, payload: NewPasswordIn, request: Request, db: DbSession) -> None:
    check_confirm(payload.password, payload.password_confirm)
    address_guard(request)
    try:
        resets.use_reset(KontenStore(db), token, payload.password, password_login=_password_login(db))
    except nexkonten.AccountError as exc:
        if exc.code in ("reset_invalid", "reset_expired"):
            address_failed(request)
        raise fail(exc) from exc


# --- The operator sends a link ---------------------------------------------------------------------------------------


@router.post("/accounts/{account_id}/reset-link", summary="Send an account a link to set a new password (operator)")
def send_link(
    account_id: Annotated[int, Path(ge=1)], payload: LinkIn, request: Request, operator: OperatorAccount,
    db: DbSession,
) -> dict[str, Any]:
    """By mail where a server is set up, the public address is known and the account's address counts (``send``);
    otherwise the link comes back once, for the operator to pass on. Also for a blocked account: the block stays.
    An account that signs in through a provider only gets its first password this way (while signing in by password
    is on)."""
    confirm_operator(request, db, operator, payload.current_password)
    by_mail = payload.send and kontenpost.can_mail(db)
    try:
        made = resets.reset_link(KontenStore(db), account_id, actor_id=operator.id, actor_confirmed=True,
                                 mail=by_mail, password_login=_password_login(db), days=payload.days)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    if made.mail is not None:
        try:
            kontenpost.send_now(db, made.mail, by=operator.display_name or operator.name, keep=False)
        except mailer.MailError as exc:
            # Mail was the way: kept, the link would stand without anybody holding it.
            resets.reset_mail_failed(KontenStore(db), account_id)
            raise error(exc.code, str(exc), 502) from exc
        return {"sent": True, "email": made.mail.to, "expires_at": made.expires_at.isoformat(), "days": payload.days}
    base = settings_service.public_url(db) or str(request.base_url).rstrip("/")
    return {"sent": False, "link": f"{base}/reset/{made.token}", "expires_at": made.expires_at.isoformat(),
            "days": payload.days}

