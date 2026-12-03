"""Entry point: the FastAPI app, routers, background tasks, the built frontend."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__, private
from .config import get_settings
from .db import SessionLocal, init_db
from .deps import whats_new_viewer
from .errors import detail
from .middleware import ForwardedProtoMiddleware, GuardMiddleware, RequestContextMiddleware, unhandled_error
from .routers import (
    about,
    ai,
    apitokens,
    app1,
    app1_more,
    app1_write,
    attachments,
    auth,
    book,
    capsules,
    diary,
    elsewhere,
    family,
    geraete,
    health,
    immich,
    invites,
    ki,
    mcp,
    oidc,
    passkeys,
    photos,
    prompts,
    push,
    resets,
    review,
    sharing,
    stats,
    teilen,
    templates,
    verbinden,
)
from .routers import avatars as avatars_router
from .routers import backups as backups_router
from .routers import connections as connections_router
from .routers import locales as locales_router
from .routers import logs as logs_router
from .routers import mail as mail_router
from .routers import server as server_router
from .routers import settings as settings_router
from .routers import totp as totp_router
from .routers import v1 as v1_router
from .security import HashingBusy, purge_sessions
from .services import (
    accounts,
    autowrite,
    backups,
    conversions,
    immich_store,
    locales,
    logs,
    media_sweep,
    notices,
    oidc_store,
    pictures,
    post_store,
    reminders,
    settings_service,
    teilen_store,
    totp,
    vault,
)
from .services import apitokens as apitokens_service
from .services import book as book_service
from .services import capsules as capsules_service
from .services import geraete as geraete_service
from .services import passkeys as passkeys_service
from .vendor import nexoidc, nexwasneu
from .vendor.nexkonten import factor as konten_factor
from .vendor.nexwasneu import api as wasneu_api

logger = logging.getLogger("nexdiary")

ROUTERS = [
    health, about, locales_router, logs_router, auth, totp_router, oidc, invites, settings_router, backups_router,
    avatars_router, apitokens, v1_router, diary, photos, attachments, sharing, teilen, ai, prompts, immich, push,
    passkeys, stats, resets, templates, capsules, family, review, book, server_router, mail_router,
    connections_router, mcp, ki, verbinden, elsewhere, geraete, app1, app1_write, app1_more,
]


def _read_log_mode() -> tuple[str, datetime | None]:
    with SessionLocal() as db:
        mode = settings_service.get(db, "log_mode")
        raw = settings_service.get(db, "log_mode_until")
    until = datetime.fromisoformat(raw).astimezone(UTC) if raw else None
    return str(mode or logs.DEFAULT_MODE), until


def _write_log_mode(mode: str, until: datetime | None) -> None:
    with SessionLocal() as db:
        settings_service.save(db, {"log_mode": mode, "log_mode_until": until.isoformat() if until else None})


def _adopt_ai() -> None:
    from .services.ai import CONFIG
    from .services.ki_store import KiStore
    from .vendor.nexki import client as ki_client
    from .vendor.nexki import settings as ki_settings

    with SessionLocal() as db:
        ki_settings.adopt(KiStore(db), CONFIG, resolver=ki_client.resolver)


def _retry_connections() -> None:
    """Revocations at a partner that was not reachable when an account disconnected (module verbinden)."""
    from .services.verbinden_store import CONFIG, VerbindenStore
    from .vendor import nexverbinden

    with SessionLocal() as db:
        nexverbinden.retry_waiting(VerbindenStore(db), CONFIG, datetime.now(UTC))


def _purge_deleted() -> None:
    from .services.konten_store import KontenStore
    from .vendor.nexkonten import manage

    with SessionLocal() as db:
        manage.purge_due(KontenStore(db))


#: The rounds of a minute between two sweeps of unused paired devices: a day.
DEVICE_SWEEP_ROUNDS = 24 * 60


async def _sweep_forever(stop: asyncio.Event) -> None:
    """Enrolments and sign-ins waiting for their second factor run out; what ran out goes from memory, ended
    sessions from the database once an hour (they stayed until someone showed them again)."""
    rounds = 0
    while not stop.is_set():
        totp.sweep()
        passkeys_service.sweep()
        book_service.sweep()
        try:
            # System mail waiting in the outbox of the shared post module (in a thread: SMTP blocks).
            await asyncio.to_thread(post_store.run_due)
        except Exception:
            logger.exception("Outbox round failed")
        if rounds % 60 == 0:
            with SessionLocal() as db:
                purge_sessions(db)
            try:
                await asyncio.to_thread(_retry_connections)
            except Exception:
                logger.exception("Retrying revocations at other nex apps failed")
            # Accounts deleted 30 days ago or longer go for good (the shared account module, konten 1.1.0).
            try:
                await asyncio.to_thread(_purge_deleted)
            except Exception:
                logger.exception("Removing deleted accounts failed")
        if rounds % DEVICE_SWEEP_ROUNDS == 0:
            # Paired devices unused for a year are disconnected, once a day (module geraete, G27).
            try:
                await asyncio.to_thread(geraete_service.sweep)
            except Exception:
                logger.exception("Disconnecting unused devices failed")
        rounds += 1
        try:
            await asyncio.wait_for(stop.wait(), 60)
        except TimeoutError:
            continue


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    logs.setup()
    # The shared backup module on this data folder (a test may have moved it since the import).
    backups.configure()
    # What a stopped backup left (hidden parts, empty archives) goes before anything else (sicherung 1.0.1).
    backups.tidy_at_start()
    # Said at every start while it lasts: a data folder on a network share can lose what people wrote.
    backups.warn_at_start()
    backups.apply_pending()
    init_db()
    # A restore that failed at this start: the operators hear it once (the log; the page says it too).
    backups.report_failed_restore()
    # The master key is there and fits the database, or the start stops here with the reason.
    vault.startup()
    # The shared module ki after an update: only what was never stored (the main switch on where a service is set up).
    _adopt_ai()
    # Books of the last run were sealed with keys that died with it.
    book_service.startup()
    apitokens_service.seal_legacy_names()
    # The single sign-in provider of the settings becomes the entry "oidc" of the list, once (backup first); at every
    # start what 0.6 changed since is taken over and the way back is written again (services/oidc_store).
    oidc_store.migrate_settings()
    # nexdiary's own Immich of before becomes the shared module's, once (backup first; services/immich_store).
    immich_store.migrate()
    # The TLS context of the calls to providers and authentik, read once here outside the event loop (vendor/nexoidc).
    await nexoidc.warm()
    private.tighten_all()
    logs.attach_store(_read_log_mode, _write_log_mode)
    logs.apply_stored_mode()
    settings = get_settings()
    for directory in (settings.media_dir, settings.locales_dir):
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
    # sprachen (E52): what a stopped upload of an own language left (hidden ``.part`` files) goes at the start.
    locales.tidy_at_start()
    added = locales.available()
    if added:
        logger.info("Languages added by the operator: %s", ", ".join(locale.code for locale in added))
    stop = asyncio.Event()
    tasks: list[asyncio.Task[None]] = []
    settings.resolved_secret_key()
    if not settings.disable_background:
        tasks.append(asyncio.create_task(logs.run_forever(stop)))
        tasks.append(asyncio.create_task(backups.run_forever(stop)))
        tasks.append(asyncio.create_task(_sweep_forever(stop)))
        tasks.append(asyncio.create_task(reminders.run_forever(stop)))
        tasks.append(asyncio.create_task(autowrite.run_forever(stop)))
        tasks.append(asyncio.create_task(capsules_service.run_forever(stop)))
        # Media files no row names (a crash between file and row): at the start, then once a day.
        tasks.append(asyncio.create_task(media_sweep.run_forever(stop)))
        # Videos waiting to be turned into H.264, one at a time; what was converting when the last process ended
        # waits again.
        conversions.start()
    else:
        conversions.recover()
    logger.info("nexdiary %s started", __version__)
    with SessionLocal() as db:
        accounts.announce_setup_code(db)
    # NEXDIARY_SECOND_FACTOR_OFF: a warning in the log while the emergency hammer holds.
    konten_factor.announce_switched_off()
    try:
        yield
    finally:
        stop.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.to_thread(conversions.stop)
        await asyncio.to_thread(notices.settle, 10)
        logger.info("nexdiary stopped")


app = FastAPI(
    title="nexdiary",
    version=__version__,
    lifespan=lifespan,
    docs_url="/api/docs" if get_settings().api_docs else None,
    openapi_url="/api/openapi.json" if get_settings().api_docs else None,
    redoc_url=None,
)
# Added last, runs first: the request id and headers wrap everything, the guard sits inside it.
app.add_middleware(GuardMiddleware)
app.add_middleware(RequestContextMiddleware)
# Outermost: the scheme a trusted proxy reports is known before anything looks at the request.
app.add_middleware(ForwardedProtoMiddleware)


@app.exception_handler(RequestValidationError)
async def _validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    fields = [".".join(str(part) for part in error.get("loc", ()) if part != "body") for error in exc.errors()]
    return JSONResponse(
        status_code=422, content={"detail": detail("invalid_input", "The input is not valid.", fields=fields)}
    )


@app.exception_handler(OverflowError)
async def _too_large_a_number(_request: Request, _exc: OverflowError) -> JSONResponse:
    # A number past what SQLite holds (an id like 99999999999999999999 in the address): not a fault of the server.
    return JSONResponse(status_code=422, content={"detail": detail("invalid_input", "The input is not valid.")})


@app.exception_handler(HashingBusy)
async def _hashing_busy(_request: Request, _exc: HashingBusy) -> JSONResponse:
    # Every slot for checking a password stayed taken for 15 s: many sign-ins at once, as in a flood of guesses.
    return JSONResponse(status_code=503, headers={"Retry-After": "5"},
                        content={"detail": detail("busy", "The server is busy. Try again in a moment.")})


@app.exception_handler(pictures.DecodersBusy)
async def _decoders_busy(_request: Request, _exc: pictures.DecodersBusy) -> JSONResponse:
    # Every decoder stayed taken: many large photos at once. A moment later it works.
    return JSONResponse(status_code=503, headers={"Retry-After": "5"},
                        content={"detail": detail("busy", "The server is busy. Try again in a moment.")})


@app.exception_handler(UnicodeEncodeError)
async def _not_unicode(_request: Request, _exc: UnicodeEncodeError) -> JSONResponse:
    # JSON may carry a lone surrogate ("\ud800"); no file name, path or database text can hold it.
    return JSONResponse(status_code=422, content={"detail": detail("invalid_input", "The input is not valid.")})


@app.exception_handler(StarletteHTTPException)
async def _plain_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    # FastAPI's own 400 for a body that is not JSON carries only a text; give it a code like every other answer.
    if exc.status_code == 400 and isinstance(exc.detail, str):
        return JSONResponse(status_code=400, content={"detail": detail("invalid_input", "The input is not valid.")})
    return await http_exception_handler(request, exc)


@app.exception_handler(vault.SealError)
async def _sealed_value_unreadable(request: Request, exc: vault.SealError) -> JSONResponse:
    # A sealed value that does not open was damaged or moved in the database. Never show something else instead.
    request_id = getattr(request.state, "request_id", None) or "-"
    logger.error("A sealed value did not open on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(status_code=500, content={"detail": detail(
        "internal_error", f"Something went wrong on the server. Request id: {request_id}", request_id=request_id)})


app.add_exception_handler(Exception, unhandled_error)

for module in ROUTERS:
    app.include_router(module.router)
# Sharing an own day from the app: the module teilen a second time, for paired devices.
app.include_router(app1_more.sharing_router)

# "What's new" from the shared module (vendor/nexwasneu): the texts of every version in the package (whatsnew/), so the
# image carries them; the banner after an update, the row on "About" and the history ask these routes.
nexwasneu.configure(nexwasneu.AppConfig(app_name="nexdiary", version=lambda: __version__,
                                        folder=Path(__file__).parent / "whatsnew", languages=("de", "en")))
app.include_router(wasneu_api.router(viewer=whats_new_viewer))

# The shared sign-in module learns who it runs in before the first request (vendor/nexoidc).
oidc_store.configure()
# The shared module teilen: the dialog "Share" of a day (since 0.14.0).
teilen_store.configure()
# The shared module immich: "Aus Immich" (since 0.15.0).
immich_store.configure()


#: Files a browser asks the server about again each time: the service worker (an old one would keep its old ways for a
#: day) and the manifest.
# The mark, the icons and the theme script too: kept ones put the old mark on a freshly installed web app (seen with a
# sister app after its new icon). test_pwa.py checks that every file at the top of public/ is listed.
FRESH = ("sw.js", "manifest.webmanifest", "logo.svg", "theme.js", "icon-192.png", "icon-512.png",
         "icon-maskable-512.png", "apple-touch-icon.png", "badge-96.png")


def _mount_frontend(target: FastAPI, dist: Path) -> None:
    index = dist / "index.html"
    if not index.exists():
        return
    if (dist / "assets").is_dir():
        target.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")
    root = dist.resolve()
    start_page = index.resolve()

    @target.post("/schnell", include_in_schema=False)
    def shared_without_worker() -> RedirectResponse:
        # The share target posts the shared photos here only when no service worker took them (it was not registered
        # yet, or the browser dropped it). The body is never read: the quick note says to share once more.
        return RedirectResponse("/schnell?geteilt=verloren", status_code=303)

    @target.get("/{path:path}", include_in_schema=False, response_model=None)
    def spa(path: str) -> FileResponse | JSONResponse:
        if path == "api" or path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": detail("not_found", "Not found.")})
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and root in candidate.parents and candidate != start_page:
            if path in FRESH:
                return FileResponse(candidate, headers={"Cache-Control": "no-cache"})
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


_mount_frontend(app, get_settings().frontend_dist)
