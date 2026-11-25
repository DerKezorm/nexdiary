"""My account › Connections and the operator's cards of the shared key module (``nexschluessel.api``, schluessel
1.0.0) under ``/api/connections``: the own API keys (make, rename, revoke), the operator's overview with blocking and
unblocking, and the switch "Interfaces". The ways of before (``/api/api-tokens``, ``/api/admin/api-tokens``) stay as
they were (``routers/apitokens.py``)."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Request

from ..db import SessionLocal
from ..deps import DbSession, require_account, require_operator
from ..services import settings_service
from ..services.schluessel_store import CONFIG, SchluesselStore
from ..vendor.nexschluessel import api


def _store(db: DbSession) -> Iterator[SchluesselStore]:
    yield SchluesselStore(db)


def _address(request: Request) -> str:
    with SessionLocal() as db:
        public = settings_service.public_url(db)
    return public or str(request.base_url).rstrip("/")


router = api.router(config=CONFIG, store=_store, account=require_account, operator=require_operator,
                    address=_address, prefix="/api/connections", tags=["keys"])
