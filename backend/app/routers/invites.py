"""The invitations that bring people in: the operator makes a link (and may send it by mail), whoever follows it makes
an account. Only the hash of the token is kept, and a link works once.

Through the shared account module (``nexkonten.invites``): the operator gives an address and a display name (never a
username), the one invited chooses display name, username, address and password; the invitation's address counts
without a link (it reached them), proven when the link went there by mail. A request of 0.12.0 (``name`` and
``password`` only) still makes an account: the username stands in for the display name, the address is the
invitation's.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Request, Response
from fastapi import Path as PathParam
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..deps import DbSession, OperatorAccount, address_failed, address_guard, client_ip, too_many
from ..errors import error
from ..models import Account as AccountRow
from ..models import Invite, utcnow
from ..security import MIN_PASSWORD, SESSION_COOKIE, brake, hash_token, session_account
from ..services import kontenpost, settings_service
from ..services.konten_store import KontenStore
from ..vendor import nexkonten, nexpost
from ..vendor.nexkonten import invites as konten_invites
from .auth import check_confirm, fail, interface_language, sign_in

logger = logging.getLogger("nexdiary.auth")

router = APIRouter(prefix="/api", tags=["invitations"])

Token = Annotated[str, PathParam(min_length=20, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]


class InviteIn(BaseModel):
    days: int = konten_invites.INVITE_DAYS_DEFAULT
    email: str = Field(default="", max_length=255)
    #: What the operator gives as the display name (the form shows it, the person may change it).
    display_name: str = Field(default="", max_length=200)
    send: bool = False


class AcceptIn(BaseModel):
    #: The username.
    name: str = Field(max_length=64)
    password: str = Field(max_length=200)
    #: Since the shared account module; left out, the request is one of 0.12.0 (see the top of this file).
    display_name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=255)
    password_confirm: str | None = Field(default=None, max_length=200)


#: Invitation mails the operator may send in an hour.
MAILS_PER_HOUR = 20
#: Taken names one sender may try when accepting invitations before it waits.
NAME_TRIES = 8


def _invite_view(invite: Invite, db: DbSession) -> dict[str, Any]:
    by = db.get(AccountRow, invite.created_by) if invite.created_by else None
    return {
        "id": invite.id,
        "email": invite.email,
        "display_name": invite.display_name or "",
        "by": by.name if by else None,
        "created_at": invite.created_at.isoformat(),
        "expires_at": invite.expires_at.isoformat(),
        # A link that ran out stays in the list (the module's ``OPEN_INVITES``) until withdrawn.
        "expired": invite.expires_at <= utcnow(),
    }


@router.get("/invites", summary="Invitations not used yet, also those that ran out (operator)")
def list_invites(_operator: OperatorAccount, db: DbSession) -> list[dict[str, Any]]:
    rows = db.scalars(select(Invite).order_by(Invite.created_at))
    return [_invite_view(invite, db) for invite in rows]


@router.post("/invites", status_code=201, summary="Invite somebody into nexdiary; the link is shown once (operator)")
def invite(payload: InviteIn, request: Request, operator: OperatorAccount, db: DbSession) -> dict[str, Any]:
    store = KontenStore(db)
    try:
        email, shown = konten_invites.invite_values(store, email=payload.email, display_name=payload.display_name)
        days = nexkonten.common.choose_days(payload.days, konten_invites.INVITE_DAYS)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    if payload.send and not email:
        raise error("invalid_email", "Sending needs a mail address.", 422)
    if payload.send:
        # A mail goes out under the operator's mail server: never with a link to an address the request made up
        # (the Host header), and not without end.
        if not settings_service.public_url(db):
            raise error("public_url_missing", "Mail needs the public address of nexdiary; the operator sets it.", 409)
        key = f"invite-mail:{operator.id}"
        if brake.wait_seconds(key, MAILS_PER_HOUR):
            raise error("too_many_attempts", "Too many invitation mails. Try again later.", 429)
        brake.failed(key, MAILS_PER_HOUR)
    if email:
        # One open invitation per address: a second one replaces the first, so no old link stays valid beside it.
        for old in db.scalars(select(Invite).where(func.lower(Invite.email) == email.lower())):
            db.delete(old)
    token = nexkonten.common.new_token()
    row = Invite(token_hash=hash_token(token), email=email, display_name=shown, created_by=operator.id,
                 expires_at=konten_invites.invite_expires_at(days), mailed=bool(payload.send))
    db.add(row)
    db.commit()
    logger.info("Invite created by=%s days=%s", operator.name, days)
    link = konten_invites.invite_link(settings_service.public_url(db), "/invite/", token,
                                      request_base=str(request.base_url).rstrip("/"))
    sent = False
    if payload.send:
        # To somebody without an account: the inviting operator's own language, the page they invite from, their
        # browser's, then the operator who stands for the server (konten 1.2.0, the same in every app).
        language = kontenpost.language_for(db, operator, interface_language(request))
        try:
            letter = nexpost.letters.compose(
                "invite", email, language=language,
                values={"by": operator.display_name or operator.name,
                        "valid": nexpost.letters.validity(language, days=days)},
                link=link,
            )
            kontenpost.deliver(db, letter)
            sent = True
        except (kontenpost.MailError, nexpost.MailError, ValueError) as exc:
            # The link was to go by mail only: kept, the invitation would stand without anybody holding its link.
            db.delete(row)
            db.commit()
            code = getattr(exc, "code", "mail_failed")
            raise error(code if code in ("mail_off", "invalid_email") else "mail_failed",
                        "The mail server did not take the mail.", 502) from exc
    return {**_invite_view(row, db), "link": link, "sent": sent}


@router.delete("/invites/{invite_id}", status_code=204, summary="Withdraw an invitation (operator)")
def withdraw(invite_id: Annotated[int, PathParam(ge=1)], _operator: OperatorAccount, db: DbSession) -> None:
    row = db.get(Invite, invite_id)
    if row is None:
        raise error("not_found", "No such invitation.", 404)
    db.delete(row)
    db.commit()


def _form(db: DbSession, request: Request, token: str) -> konten_invites.InviteForm:
    """The invitation's form, or 404. A link that does not hold counts as a failure of the address: invitation links
    are no way to guess at."""
    address_guard(request)
    try:
        return konten_invites.invite_form(KontenStore(db), token)
    except nexkonten.AccountError as exc:
        address_failed(request)
        raise fail(exc) from exc


@router.get("/invite/{token}", summary="Whether an invitation holds, and the form it fills (no sign-in needed)")
def invite_state(token: Token, request: Request, db: DbSession) -> dict[str, Any]:
    form = _form(db, request, token)
    signed_in = session_account(db, request.cookies.get(SESSION_COOKIE))
    return {"min_password": MIN_PASSWORD, "signed_in_as": signed_in.name if signed_in else None,
            "display_name": form.display_name, "name": form.username, "email": form.email}


@router.post("/invite/{token}", summary="Accept an invitation with a new account")
def accept(token: Token, payload: AcceptIn, request: Request, response: Response, db: DbSession) -> dict[str, Any]:
    # A name that is taken must be said, so the person can pick another; the brake keeps it from being a way to try
    # names one after another.
    key = "invite-name:" + client_ip(request)
    wait = brake.wait_seconds(key, NAME_TRIES)
    if wait:
        raise too_many(wait)
    check_confirm(payload.password, payload.password_confirm)
    if not settings_service.get(db, "password_login"):
        raise error("password_login_off", "Sign-in with a password is turned off.", 403)
    store = KontenStore(db)
    form = _form(db, request, token)
    older = payload.display_name is None
    invited = store.find_invite(token)
    mailed = bool(invited is not None and getattr(invited.rights, "mailed", False))
    try:
        accepted = konten_invites.accept_invite(
            store, token,
            display_name=payload.display_name or "",
            username=payload.name,
            email=form.email if older else (payload.email or ""),
            password=payload.password,
            # The invitation chooses no language: the new account follows its browser (konten 1.2.0).
            language="",
            browser=request.headers.get("accept-language", ""),
            mail=kontenpost.can_mail(db),
            older_request=older,
            proven=mailed,
        )
    except nexkonten.AccountError as exc:
        if exc.code in ("username_taken", "display_name_taken"):
            brake.failed(key, NAME_TRIES)
        raise fail(exc) from exc
    kontenpost.send_later(accepted.mail)
    account = db.get(AccountRow, int(accepted.account.id))
    assert account is not None
    return sign_in(db, request, response, account)
