"""Immich through the shared module immich (``vendor/neximmich``, since 0.15.0), and nexdiary's own suggestions.

- ``/api/immich/…`` are the module's routes with the browser's session: the person's card (connect with a key of
  one's own, check, disconnect), the dialog "Aus Immich" (timeline, new in Immich, albums, search, small pictures),
  taking a photo (``POST /api/immich/assets/{id}/take`` with ``{"target": {"date", "note", "text"}}``, kept as an
  upload, ``services/immich_store.py``), and the operator's card (``/api/immich/admin``: allowed, the one address).
- ``GET /api/immich/day`` and ``GET /api/immich/lately`` are nexdiary's: the photos of a day and what was uploaded
  lately, marked with the photo taken from them (``services/immich_days.py``).

nexdiary has no app interface under ``/api/app/1`` yet (as for the module teilen); once it has, the module's routes go
there a second time without setting up, and ``immich`` into ``hello.features``. Every request of a person goes through
nexdiary's brakes (``services/brakes.py``) as before the move. The routes of before (``/api/immich/photos…``,
``/api/settings/immich``) are gone with the move: only the page used them.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request

from ..deps import Account, DbSession, require_account
from ..errors import error
from ..models import Account as AccountRow
from ..services import brakes, diary, immich_days
from ..services.immich_store import refresh_moved, request_store, viewer_of
from ..vendor.neximmich import api as immich_api

PREFIX = "/api/immich"
#: The bodies of the module under names of their own: nexdiary's own schemas stay as they are.
SCHEMA_NAMES = {"KeyIn": "ImmichKeyIn", "SearchIn": "ImmichSearchIn", "TakeIn": "ImmichTakeIn",
                "AdminIn": "ImmichAdminIn"}


def _brake(request: Request, account_id: int) -> None:
    """The brakes of before: small pictures many, lists and searches fewer; taking counts as an upload, in the store's
    ``admit`` (only once it is clear that the place takes it)."""
    path = request.url.path
    if path.endswith("/thumbnail"):
        brakes.take("immich_thumb", account_id)
    elif request.method == "GET" and path == PREFIX:
        return
    elif not path.endswith("/take") and not path.startswith(f"{PREFIX}/admin"):
        brakes.take("immich_browse", account_id)


def _viewer(request: Request, account: Annotated[AccountRow, Depends(require_account)]) -> Any:
    _brake(request, account.id)
    if request.method == "GET" and request.url.path == PREFIX:
        refresh_moved(account)
    return viewer_of(account)


def _refusal(code: str, message: str, status: int, values: dict[str, Any]) -> Exception:
    return error(code, message, status, **values)


router = APIRouter(tags=["immich"])


@router.get(f"{PREFIX}/day", summary="The photos of one day in the own Immich, oldest first, marked when taken")
def photos_of_day(account: Account, db: DbSession,
                  date: Annotated[str, Query(max_length=10)] = "") -> dict[str, Any]:
    day = diary.check_date(account, date) if date else diary.note_day(account).isoformat()
    return immich_days.photos_of_day(db, account, day)


@router.get(f"{PREFIX}/lately", summary="What was uploaded to the own Immich lately, marked when taken for the day")
def lately(account: Account, db: DbSession, date: Annotated[str, Query(max_length=10)] = "") -> dict[str, Any]:
    day = diary.check_date(account, date) if date else diary.note_day(account).isoformat()
    return immich_days.lately(db, account, day)


router.include_router(immich_api.router(viewer=_viewer, store=request_store, prefix=PREFIX, setup=True,
                                        error=_refusal, tags=["immich"], schema_names=SCHEMA_NAMES))
