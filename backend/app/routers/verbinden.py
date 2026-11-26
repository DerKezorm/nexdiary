"""Connecting nexdiary with the other nex apps (module verbinden 0.1.4, plan "Entwurf Apps verbinden"): the module's
fixed places, ``/.well-known/nex-app``, ``/api/connect/…`` (the account's card, the consent, the return, the
operator's switches and addresses, and the token, revoke and retire routes between the apps), over nexdiary's tables
(``services/verbinden_store.py``). nexdiary had no connection with another nex app before.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import HTTPException, Request

from ..db import SessionLocal
from ..deps import DbSession, require_account, require_operator
from ..errors import detail
from ..services import settings_service
from ..services.verbinden_store import CONFIG, VerbindenStore
from ..vendor.nexverbinden import Refused
from ..vendor.nexverbinden import api as verbinden_api


def store(db: DbSession) -> VerbindenStore:
    return VerbindenStore(db)


def _address(request: Request) -> str:
    """Where the other apps and the browser reach nexdiary: the public address, else the one of this request."""
    with SessionLocal() as db:
        return settings_service.public_url(db) or str(request.base_url).rstrip("/")


logger = logging.getLogger("nexdiary.connect")


def disconnected(_store: Any, account_id: Any, partner: str) -> None:
    """V-13: a connection ended here (Trennen) or at the partner (its revocation). nexdiary keeps nothing of a partner
    beside the connection itself (the look back and the people are asked live, a mention in an entry stays the
    person's text and shows as the name without the connection), so there is nothing to drop; one line for the log."""
    logger.info("A connection ended account_id=%s partner=%s", account_id, partner)


def _error(refusal: Refused) -> Exception:
    values = {name: value for name, value in refusal.as_dict().items() if name not in ("code", "message")}
    return HTTPException(status_code=refusal.status, detail=detail(refusal.code, refusal.message, **values))


router = verbinden_api.router(config=CONFIG, store=store, account=require_account, operator=require_operator,
                              address=_address, error=_error, tags=["connect"],
                              on_disconnected=lambda db, account_id, partner: disconnected(db, account_id, partner))
