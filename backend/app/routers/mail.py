"""Server › Mail: the routes of the shared post module 1.1.0 (``nexpost.api``) under ``/api/server/mail``: the view,
saving the mail server, the test mail in the language of the page. The ways of before (``/api/settings`` with its
``smtp_*`` fields, ``POST /api/settings/mail-test``) stay as they were."""

from __future__ import annotations

from collections.abc import Iterator

from ..deps import DbSession, require_operator
from ..errors import error
from ..services.post_store import PostStore
from ..vendor.nexpost import api


def _store(db: DbSession) -> Iterator[PostStore]:
    yield PostStore(db)


router = api.router(operator=require_operator, store=_store, prefix="/api/server/mail", error=error, tags=["mail"])
