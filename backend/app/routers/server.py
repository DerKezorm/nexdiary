"""The ways of the settings pages that came with the shared account module 1.1.0 (plan "Einstellungen"):

- ``/api/server/sign-in``: the card "Anmeldung" (password sign-in, second factor for everybody, passkeys) with the
  module's rules (``nexkonten.signin``); the public address stays on ``PUT /api/settings``;
- ``/api/server/readiness``: "Ready for the internet?" from the module (``nexkonten.readiness``) with nexdiary's own
  points (entries encrypted, master key saved);
- ``/api/me/theme``: light, dark or as the system, kept at the account (``profile.mode``).

The ways of before (``/api/settings``, ``/api/settings/readiness``, ``/api/me/preferences``) stay as they were.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, StrictBool

from ..deps import Account, DbSession, OperatorAccount, confirm_operator
from ..services import readiness, settings_service
from ..services.konten_store import KontenStore
from ..vendor import nexkonten
from ..vendor.nexkonten import profiles, signin
from .auth import fail

logger = logging.getLogger("nexdiary.settings")

router = APIRouter(prefix="/api", tags=["settings"])


def _view(db: DbSession, operator: Any) -> dict[str, Any]:
    return {
        **signin.view(KontenStore(db), operator.id, provider_checked=bool(operator.provider_checked)),
        "public_url": settings_service.get(db, "public_url") or "",
    }


@router.get("/server/sign-in", summary="The switches of the sign-in and what may change now")
def sign_in_view(operator: OperatorAccount, db: DbSession) -> dict[str, Any]:
    return _view(db, operator)


class SignInChangeIn(BaseModel):
    password_login: StrictBool | None = None
    factor_required: StrictBool | None = None
    passkeys_allowed: StrictBool | None = None
    #: The operator's password: asked when the second factor for everybody goes off.
    current_password: str = Field(default="", max_length=200)


@router.put("/server/sign-in", summary="Change the sign-in with the module's rules")
def sign_in_change(payload: SignInChangeIn, request: Request, operator: OperatorAccount,
                   db: DbSession) -> dict[str, Any]:
    store = KontenStore(db)
    confirmed = False
    weaker = payload.factor_required is False and store.factor_required()
    if weaker:
        # Weaker for everybody: the operator's own password once more (a provider's account: a fresh sign-in there),
        # counted at the brake like every confirmation.
        confirm_operator(request, db, operator, payload.current_password)
        confirmed = True
    try:
        signin.change(store, operator.id, password_login=payload.password_login,
                      factor_required=payload.factor_required, passkeys_allowed=payload.passkeys_allowed,
                      actor_confirmed=confirmed, provider_checked=bool(operator.provider_checked))
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    logger.warning("Sign-in settings changed by=%s", operator.name)
    return _view(db, operator)


@router.get("/server/readiness", summary="Ready for the internet? The module's card with nexdiary's own points")
def readiness_view(request: Request, operator: OperatorAccount, db: DbSession) -> dict[str, Any]:
    return readiness.module_check(db, request, operator)


class ThemeIn(BaseModel):
    theme: str = Field(max_length=16)


@router.put("/me/theme", summary="Light, dark or as the system, for the account on every device")
def set_theme(payload: ThemeIn, account: Account, db: DbSession) -> dict[str, str]:
    try:
        changed = profiles.change_theme(KontenStore(db), account.id, payload.theme)
    except nexkonten.AccountError as exc:
        raise fail(exc) from exc
    return {"theme": changed.theme}
