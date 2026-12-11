"""The iPhone, iPad and Mac app's pairing and devices: the routes of the shared module geraete (``vendor/nexgeraete``),
the same in every nex app, over nexdiary's tables (``services/geraete.py``).

Browser (``/api``, sessions only; a device's key hears ``403 browser_only``): ``/app-pairing`` (QR code and the code to
type), ``/app-connect`` (the page the app opens to sign in), ``/app-devices`` (list, rename, disconnect, the kinds of
notification per device), ``/server/accounts/{id}/devices`` (the operator).

App (``/api/app/1``, a device key in ``Authorization``): from the module ``hello``, ``pairing/{id}/key``,
``pairing/code``, ``devices``, ``device``, ``push`` and ``push/kinds``; nexdiary's own routes (``routers/app1.py``) and
the module teilen under ``/api/app/1/sharing`` (``hello.features`` ``shares``). An own route takes the module's check of
a key (``Device``).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from .. import __version__
from ..db import SessionLocal
from ..deps import client_ip, require_account, require_operator
from ..errors import error
from ..models import Account as AccountRow
from ..services import geraete, settings_service
from ..services.oidc_store import SqlStore
from ..services.teilen_store import request_store, viewer_of
from ..vendor import nexgeraete
from ..vendor.nexgeraete import api
from ..vendor.nexgeraete.model import Device as ModuleDevice
from ..vendor.nexgeraete.model import Holder
from ..vendor.nexkonten.brake import BRAKE
from ..vendor.nexoidc import providers
from ..vendor.nexteilen import api as teilen_api
from .teilen import SCHEMA_NAMES

#: What nexdiary offers the app under ``/api/app/1`` besides the module's routes, the same in ``hello`` and ``me``
#: (contract ``vertrag-app1.md`` 2): the diary itself (``routers/app1.py``), waiting for changes, sharing (module
#: teilen) and the lean ways to the AI, the review, the statistics, the book, the time capsules and the family question;
#: ``feelings``: notes and days take a feeling (``feeling`` in their bodies is known only from then on);
#: ``feeling_stats``: the statistics carry ``feelings`` (0.22.0).
FEATURES = ("diary", "wait", teilen_api.FEATURE, "ai", "review", "stats", "book", "capsules", "family", "feelings",
            "feeling_stats")


def features() -> list[str]:
    """``FEATURES``, and ``push`` while a relay is named: only then can the server tell a device anything."""
    return [*FEATURES, *(["push"] if geraete.relay_url() else [])]

#: The dependency of nexdiary's own ``/api/app/1`` routes: the paired device and its account, or the module's
#: refusal (``device_disconnected``, ``account_blocked``, ``app_disabled`` …).
device = api.device(config=geraete.CONFIG, store=geraete.store, clock=geraete.clock)
Device = Annotated[nexgeraete.Caller, Depends(device)]


def _address(_request: Request) -> str:
    """The public address from the settings wins: whoever opens nexdiary at home by its IP address still wants the
    app to know the one that works on the way."""
    with SessionLocal() as db:
        return settings_service.public_url(db)


def _on_paired(holder: Holder, found: ModuleDevice) -> None:
    geraete.on_paired(holder, found)


def hello() -> api.NexgeraeteHello:
    """What nexdiary answers at ``GET /api/app/1/hello`` (no sign-in) besides the module's ``pairing``: how an account
    signs in and what the app finds here."""
    with SessionLocal() as db:
        ways = []
        if settings_service.get(db, "password_login"):
            ways.append("password")
        if providers.public_list(SqlStore(db)):
            ways.append("oidc")
    return api.NexgeraeteHello(version=__version__, sign_in=ways, features=features())


router = APIRouter()
router.include_router(api.browser_router(
    config=geraete.CONFIG, store=geraete.store, account=require_account, operator=require_operator,
    address=_address, send=geraete.send, clock=geraete.clock,
))
router.include_router(api.app_router(
    config=geraete.CONFIG, store=geraete.store, brake=BRAKE, on_paired=_on_paired, sender=client_ip,
    send=geraete.send, clock=geraete.clock, hello=hello,
))


def _device_viewer(caller: Device) -> Any:
    """Who asks on ``/api/app/1/sharing``: the account of the paired device, as the page's session would be."""
    with SessionLocal() as db:
        row = db.get(AccountRow, int(caller.holder.id))
        if row is None or row.out:
            raise error("account_blocked", "This account cannot be used.", 401)
        db.expunge(row)
    return viewer_of(row)


def _refusal(code: str, message: str, status: int, field: str | None = None) -> Exception:
    return error(code, message, status, **({"field": field} if field else {}))


# The dialog "Share" of a day for the app: the same routes as ``/api/sharing`` (``routers/teilen.py``), who asks is the
# account of the device key.
router.include_router(teilen_api.router(viewer=_device_viewer, store=request_store, prefix="/api/app/1/sharing",
                                        error=_refusal, tags=["app"], schema_names=SCHEMA_NAMES))
