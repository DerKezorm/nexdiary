"""Sharing a day through the shared module teilen (``vendor/nexteilen``, since 0.14.0): the dialog "Share" of the page
asks ``/api/sharing/…`` (the people of the server with their pictures, who sees the day and with what, share, set the
switches of one person's share, take it back, leave a day shared with oneself). The thing is ``day``, its id
``<owner>-<date>`` (``services/teilen_store.py``).

nexdiary has no app interface under ``/api/app/1`` yet; once it has, the same routes go there a second time and
``nexteilen.api.FEATURE`` into its ``hello.features``. The routes of before (``/api/days/{date}/shares`` with the whole
list of people, ``/api/shared…``) stay as they are (``routers/sharing.py``); the people a day is shared with still read
it, send their heart and see it as new there."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from ..deps import Account
from ..errors import error
from ..services.teilen_store import request_store, viewer_of
from ..vendor.nexteilen import api as teilen_api

PREFIX = "/api/sharing"
#: The bodies of the module under names of their own: nexdiary has three schemas called ``LinkIn`` already.
SCHEMA_NAMES = {"LevelIn": "ShareLevelIn", "LinkIn": "ShareLinkIn"}


def _viewer(account: Account) -> Any:
    return viewer_of(account)


def _refusal(code: str, message: str, status: int, field: str | None = None) -> Exception:
    return error(code, message, status, **({"field": field} if field else {}))


router: APIRouter = teilen_api.router(viewer=_viewer, store=request_store, prefix=PREFIX, error=_refusal,
                                      tags=["sharing"], schema_names=SCHEMA_NAMES)
