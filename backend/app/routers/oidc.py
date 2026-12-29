"""Sign-in through OpenID Connect providers, their list, linking, and the authentik button.

The protocol, who an identity is, the provider list and the button live in the shared module ``vendor/nexoidc``
(the same in every nex app); this router puts nexdiary around it:
sessions with their stages, the sign-in brake, the password asked again before linking (an account without one confirms
itself at the provider it is linked to), nexdiary's own second factor, and the error answers.

The return leg is a browser redirect, not an API answer: the provider sends the browser back with GET, and a human
sees whatever comes out. So every outcome of a callback ends in a redirect: to ``/`` with the session cookie (or to
the sign-in page, which sets up a second factor first where the operator asks for one), to the sign-in page with
``?error=<code>``, to ``/login?step=code`` when the code of nexdiary's own second factor is still due, or to the
account page after linking. A direct link opened without a session survives the way: the sign-in page hands its
``next`` to the start, a cookie beside the attempt keeps it, and the return lands there (or hands it on to the code
step, the setup of a second factor or the sign-in page after a refusal); only a page of nexdiary's own
(``landing.safe_next``).

A sign-in through a provider opens exactly the account its link names (``(provider_id, subject)``), never one found by
an address or a name; the diary of that account is read with its own data key, as after its password.

Paths (all below ``/api/oidc``):

| Method | Path | Who |
|---|---|---|
| GET | ``/providers`` | anybody: slug and label of the active entries (sign-in and invitation page) |
| GET, POST | ``/admin/providers`` | operator: the list (never a secret), add one |
| PUT | ``/admin/providers/order`` | operator: ``{"ids": [...]}`` |
| PUT, DELETE | ``/admin/providers/{id}`` | operator: save (``dropped`` links), remove (``count``, ``only``) |
| GET | ``/admin/providers/{id}/impact?issuer=`` | operator: the numbers for the two confirmations |
| GET | ``/{slug}/start[?invite=<token>][&next=<page>][&fresh=1]`` | anybody: off to the provider |
| GET | ``/{slug}/callback``, ``/callback`` | anybody: the return (the second belongs to the entry ``oidc``) |
| GET | ``/me`` | signed in: every active entry (``linking.overview``) |
| POST, DELETE | ``/{slug}/link`` | signed in: link (``{"password"}`` → ``{"url"}``), unlink |
| DELETE | ``/admin/accounts/{account}/links/{provider}`` | operator, with the own password |
| POST | ``/authentik/setup`` | operator: ``{"url", "token", "confirm_issuer_change", "public_url"}``, 200 with steps |
| GET | ``/authentik/address`` | operator: what the authentik card shows about the public address |
| POST | ``/authentik/address`` | operator: ``{"public_url", "confirm"}`` saves it ("Use it only"); 409 asks first |
| GET | ``/authentik/blueprint`` | operator: ``nexdiary-authentik.yaml`` (409 ``public_url_needed`` without address) |

The fixed paths (``/providers``, ``/me``, ``/admin/…``, ``/authentik/…``) never hide a path of an entry: an entry's own
paths are ``/{slug}/start``, ``/{slug}/callback`` and ``/{slug}/link``, and the button names its entry ``authentik``.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, replace
from typing import Annotated, Any
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Path, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from ..config import get_settings
from ..db import SessionLocal
from ..deps import (
    Account,
    DbSession,
    OperatorAccount,
    client_ip,
    confirm_operator,
    confirmed_without_password,
    has_password,
    reauth_failed,
    reauth_guard,
    reauth_succeeded,
)
from ..errors import error
from ..models import STAGE_FULL, STAGE_SETUP
from ..models import Account as AccountRow
from ..security import SESSION_COOKIE, brake, current_session
from ..services import accounts, logs, notices, totp
from ..services.landing import safe_next
from ..services.oidc_store import SqlStore
from ..vendor.nexoidc import OidcError, ProviderInvalid, attempt, authentik, flow, linking, providers
from ..vendor.nexoidc import accounts as oidc_accounts
from ..vendor.nexoidc.config import current
from . import auth as auth_router
from .auth import OperatorConfirmIn, secure_cookie

router = APIRouter(prefix="/api/oidc", tags=["oidc"])
logger = logging.getLogger("nexdiary.oidc")

#: Where the sign-in page asks for the code of nexdiary's own second factor after a provider that is not trusted.
CODE_STEP = "/login?step=code"
#: Codes that cost nothing to produce (a forged return, a braked sender, a provider that is not there): they never
#: count against the sender.
FREE_REFUSALS = ("oidc_state_mismatch", "too_many_attempts", "oidc_not_configured")
#: The page a direct link asked for travels next to the attempt (the module's cookie knows nothing of it), at the same
#: path and for as long; it is checked by ``safe_next`` going in and coming back.
NEXT_COOKIE = "nexdiary_oidc_next"


def _next_cookie() -> str:
    """With the suffix that keeps two instances on one host apart (``NEXDIARY_COOKIE_SUFFIX``), as the module's
    attempt cookie (``AppConfig.cookie_suffix``)."""
    return NEXT_COOKIE + get_settings().cookie_name_suffix()


def _with_next(location: str, landing: str | None) -> str:
    """``location`` (a page of the sign-in) with the page a direct link asked for, so it lands there afterwards."""
    if not landing:
        return location
    return location + ("&" if "?" in location else "?") + f"next={quote(landing, safe='')}"


class ProviderIn(BaseModel):
    label: str = Field(max_length=200)
    slug: str = Field(default="", max_length=100)
    issuer: str = Field(max_length=600)
    client_id: str = Field(max_length=300)
    client_secret: str = Field(default="", max_length=2000)
    scopes: str = Field(default="openid profile email", max_length=500)
    enabled: bool = True
    auto_create: bool = False
    #: "The provider checks the second factor itself" (on for a new entry). Turned on without a password
    #: of the operator; "Require a second factor" itself still asks for it.
    trusts_second_factor: bool = True

    def form(self) -> providers.Form:
        return providers.Form(**self.model_dump())


class PasswordIn(BaseModel):
    password: str = Field(max_length=200)


class SetupIn(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    token: str = Field(min_length=1, max_length=2000)
    #: The operator answered the question before an issuer change (the module stops with ``issuer_change`` until then).
    confirm_issuer_change: bool = False
    #: The address the card proposed (the browser's) and the operator confirmed, while nexdiary has none of its own.
    public_url: str = Field(default="", max_length=400)


class AddressIn(BaseModel):
    public_url: str = Field(max_length=400)
    #: The operator answered the question that came back as 409 ``public_url_change``.
    confirm: bool = False


class OrderIn(BaseModel):
    ids: list[int] = Field(max_length=200)


@contextmanager
def store() -> Iterator[SqlStore]:
    with SessionLocal() as db:
        yield SqlStore(db)


def _base(request: Request) -> str:
    return str(request.base_url)


def _redirect(target: flow.Redirect, request: Request, *, landing: str | None = None) -> RedirectResponse:
    """The module's way on as a response: 303 (the browser loads the target with GET whatever way it came), the
    attempt cookie set or deleted where the module says; the page a direct link asked for goes with it. ``landing``:
    a refused sign-in keeps the page asked for, so a second try still lands there."""
    location = target.location
    if location.startswith(current().login_page + "?"):
        location = _with_next(location, landing)
    response = RedirectResponse(location, status_code=303)
    cookie = target.cookie
    secure = cookie.secure or secure_cookie(request)
    if cookie.max_age == 0:
        response.delete_cookie(cookie.name, path=cookie.path, secure=secure, httponly=True, samesite="lax")
        response.delete_cookie(_next_cookie(), path=cookie.path, secure=secure, httponly=True, samesite="lax")
    else:
        response.set_cookie(cookie.name, cookie.value, max_age=cookie.max_age, path=cookie.path,
                            httponly=cookie.http_only, samesite="lax", secure=secure)
    return response


def _form_error(exc: ProviderInvalid) -> Exception:
    return error(exc.code, exc.message, 422, field=exc.field)


# --- The provider list -------------------------------------------------------------------------------------------


@router.get("/providers", summary="The active sign-in providers: slug and label (no sign-in needed)")
def public_providers() -> list[dict[str, str]]:
    # Public: the sign-in and invitation pages ask before anybody is signed in. Nothing but the buttons leaves.
    with store() as s:
        return providers.public_list(s)


@router.get("/admin/providers", summary="The provider list for the operator (never a secret)")
def admin_providers(_operator: OperatorAccount, request: Request) -> list[dict[str, Any]]:
    with store() as s:
        return [providers.admin_view(entry, _base(request), len(s.links_of_provider(entry.id)))
                for entry in s.list_providers()]


@router.post("/admin/providers", status_code=201, summary="Add a provider; the issuer is checked by discovery")
async def add_provider(payload: ProviderIn, operator: OperatorAccount, request: Request) -> dict[str, Any]:
    with store() as s:
        try:
            created = await providers.create(s, payload.form())
        except ProviderInvalid as exc:
            raise _form_error(exc) from exc
        logger.info("OIDC provider %s added by=%s", created.slug, operator.name)
        return providers.admin_view(created, _base(request), 0)


@router.put("/admin/providers/order", summary="Put the providers in this order (the drag handle)")
def order_providers(payload: OrderIn, _operator: OperatorAccount) -> list[dict[str, str]]:
    with store() as s:
        try:
            providers.reorder(s, payload.ids)
        except ProviderInvalid as exc:
            raise _form_error(exc) from exc
        return providers.public_list(s)


@router.put("/admin/providers/{provider_id}", summary="Save a provider; another issuer drops its links")
async def save_provider(
    provider_id: Annotated[int, Path(ge=1)], payload: ProviderIn, operator: OperatorAccount, request: Request
) -> dict[str, Any]:
    with store() as s:
        try:
            saved, dropped = await providers.update(s, provider_id, payload.form())
        except ProviderInvalid as exc:
            raise _form_error(exc) from exc
        logger.info("OIDC provider %s saved by=%s", saved.slug, operator.name)
        view = providers.admin_view(saved, _base(request), len(s.links_of_provider(saved.id)))
        return {**view, "dropped": dropped}


@router.get("/admin/providers/{provider_id}/impact", summary="Who loses a link when the issuer changes or it goes")
def provider_impact(
    provider_id: Annotated[int, Path(ge=1)],
    _operator: OperatorAccount,
    issuer: Annotated[str, Query(max_length=600)] = "",
) -> dict[str, Any]:
    with store() as s:
        if s.get_provider(provider_id) is None:
            raise error("provider_unknown", "No such provider.", 404, field="id")
        removal = providers.removal_impact(s, provider_id)
        change = providers.issuer_change_impact(s, provider_id, issuer) if issuer else 0
        return {"issuer_change": change, **asdict(removal)}


@router.delete("/admin/providers/{provider_id}", summary="Remove a provider with its links")
def remove_provider(provider_id: Annotated[int, Path(ge=1)], operator: OperatorAccount) -> dict[str, Any]:
    with store() as s:
        try:
            impact = providers.remove(s, provider_id)
        except ProviderInvalid as exc:
            raise _form_error(exc) from exc
    logger.info("OIDC provider %s removed by=%s", provider_id, operator.name)
    return asdict(impact)


# --- Start and return --------------------------------------------------------------------------------------------


def _brake_key(request: Request) -> str:
    return "oidc:" + client_ip(request)


def ask_again(url: str) -> str:
    """The provider's address with ``prompt=login`` (OpenID Connect Core 3.1.2.1): the provider asks for the sign-in
    again instead of passing its running session through. The shared module builds the address; this only adds to its
    query. No ``max_age=0`` beside it: some providers ask without end then."""
    parts = urlsplit(url)
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key != "prompt"]
    return urlunsplit(parts._replace(query=urlencode([*query, ("prompt", "login")])))


@router.get("/{slug}/start", summary="Send the browser to the provider (no sign-in needed)")
async def start(
    slug: Annotated[str, Path(max_length=40)],
    request: Request,
    invite: Annotated[str | None, Query(max_length=64, pattern=r"^[A-Za-z0-9_-]+$")] = None,
    # No length rule here: a ``next`` too long or not one of ours is dropped by ``safe_next``, never a JSON refusal.
    next_path: Annotated[str | None, Query(alias="next")] = None,
    # An account without a password confirms a change with a fresh sign-in (``deps.fresh_from_provider``).
    fresh: bool = False,
) -> RedirectResponse:
    # Public: this is the sign-in button. Failures land on the sign-in page with a code. ``next`` is the page the
    # button was pressed for (a direct link, the pairing of the app); only a page of nexdiary's own goes along.
    landing = safe_next(next_path)
    with store() as s:
        try:
            if brake.wait_seconds(_brake_key(request)):
                raise OidcError("too_many_attempts", "sender is braked")
            target = await flow.begin(s, slug, request_base=_base(request), invite=invite)
        except OidcError as exc:
            return _redirect(flow.refused(exc, None), request, landing=landing)
    if fresh:
        target = replace(target, location=ask_again(target.location))
    response = _redirect(target, request)
    cookie = target.cookie
    secure = cookie.secure or secure_cookie(request)
    if landing:
        response.set_cookie(_next_cookie(), landing, max_age=cookie.max_age, path=cookie.path, httponly=True,
                            samesite="lax", secure=secure)
    else:
        # A page an earlier, unfinished attempt asked for is not this sign-in's.
        response.delete_cookie(_next_cookie(), path=cookie.path, secure=secure, httponly=True, samesite="lax")
    return response


def _waiting_step(db: Any, row: AccountRow, *, trusted: bool) -> tuple[str, bool] | None:
    """After a provider not trusted with the second factor, as after the password (``common.next_step``): the second
    step the sign-in page shows and whether it takes a code, or None where the account goes on without one (a passkey
    is a way in of its own while the operator asks no factor of everybody). The page learns what the answer of the
    password step tells it: ``passkey=1`` the account has a passkey, ``code=0`` no code is taken (a passkey only, no
    recovery code left)."""
    from ..services.konten_store import KontenStore
    from ..vendor import nexkonten

    store = KontenStore(db)
    konto = store.get_account(row.id)
    if konto is None:
        return None
    step = nexkonten.common.next_step(store, konto, provider_checked=trusted)
    if step not in (nexkonten.NEXT_SECOND_FACTOR, nexkonten.NEXT_PASSKEY):
        return None
    code = step == nexkonten.NEXT_SECOND_FACTOR or bool(store.recovery_hashes(row.id))
    location = CODE_STEP
    if totp.passkey_count(db, row.id) > 0:
        location += "&passkey=1"
    if not code:
        location += "&code=0"
    return location, code


def _full_session(db: Any, request: Request) -> int | None:
    """The account of this browser's session, if it is a full one: a session that still owes its second factor
    reaches nothing else either (``deps.require_account``), so it links nothing."""
    found = current_session(db, request.cookies.get(SESSION_COOKIE))
    if found is None or found[0].stage != STAGE_FULL or totp.setup_required(db, found[1]):
        return None
    return found[1].id


async def _returned(slug: str, request: Request) -> RedirectResponse:
    """The return from the provider. The order is the module's: the provider's own error, our cookie and state, the
    single use of the state, then the provider; nothing is written before all that passed."""
    cookie = request.cookies.get(current().cookie_name)
    landing = safe_next(request.cookies.get(_next_cookie()))
    key = _brake_key(request)
    # Only a return that brings an attempt this server started may cost its sender a try: a bare ``?error=``, a slug
    # nobody has or a made-up cookie would otherwise let a stranger lock everybody behind one proxy out for nothing.
    ours = attempt.read(cookie) is not None
    with store() as s:
        try:
            if brake.wait_seconds(key):
                raise OidcError("too_many_attempts", "sender is braked")
            arrival = await flow.finish(s, slug, cookie=cookie, params=dict(request.query_params))
            if arrival.started.linking:
                # Either step of a linking: an account without a password confirms itself first, then links.
                onward = await linking.finish(s, arrival, _full_session(s.db, request), request_base=_base(request))
                brake.succeeded(key)
                return _redirect(onward, request)
            signed = oidc_accounts.sign_in(s, arrival)
        except OidcError as exc:
            if ours and exc.code not in FREE_REFUSALS:
                brake.failed(key)
            return _redirect(flow.refused(exc, cookie), request, landing=landing)
        brake.succeeded(key)
        row = s.db.get(AccountRow, signed.account_id)
        assert row is not None
        logs.set_actor(row.name)
        if signed.second_factor_due:
            # The entry does not trust the provider with the second factor and the account has one here (a code or a
            # passkey): the app decides as after the password (``common.next_step``, konten 1.4.0), the same waiting
            # sign-in, the second step of the sign-in page finishes it.
            waiting = _waiting_step(s.db, row, trusted=arrival.provider.trusts_second_factor)
            if waiting is not None:
                response = _redirect(flow.arrived(arrival, _with_next(waiting[0], landing)), request)
                auth_router.park(request, response, s.db, row, True, code=waiting[1])
                logger.info("Provider accepted, second factor waiting name=%s", row.name)
                return response
        response = _redirect(flow.arrived(arrival, landing), request)
        # A provider that checks the second factor itself has checked it: this session is not sent to set one up. The
        # same account signing in with its password is asked as before (``totp.setup_required``).
        stage = auth_router.start(s.db, request, response, row,
                                  provider_checked=arrival.provider.trusts_second_factor)
        if stage == STAGE_SETUP:
            # An account without a second factor where one is required (konten 1.4.0: also one without a password,
            # which adds a passkey there, unless none can be added here): the sign-in page sets it up first.
            response.headers["location"] = _with_next(current().login_page, landing)
            logger.info("Signed in via OIDC, second factor to be set up first name=%s", row.name)
        return response


@router.get("/callback", summary="The return from the provider of the entry oidc (the address before the list)")
async def legacy_callback(request: Request) -> RedirectResponse:
    return await _returned("oidc", request)


@router.get("/{slug}/callback", summary="The return from the provider (no sign-in needed)")
async def callback(slug: Annotated[str, Path(max_length=40)], request: Request) -> RedirectResponse:
    return await _returned(slug, request)


# --- My account --------------------------------------------------------------------------------------------------


@router.get("/me", summary="The active providers and whether the own account is linked to each")
def my_providers(account: Account) -> list[dict[str, Any]]:
    with store() as s:
        row = s.db.get(AccountRow, account.id)
        return linking.overview(s, account.id, with_password=has_password(row)) if row is not None else []


@router.post("/{slug}/link", summary="Start linking the own account to a provider; needs the password")
async def link_start(
    slug: Annotated[str, Path(max_length=40)], payload: PasswordIn, request: Request, response: Response,
    account: Account,
) -> dict[str, str]:
    """Linking hands the account to whoever the browser is at the provider, so the person proves it is them: a page
    elsewhere cannot start it (the tab header), and neither can somebody at an unattended browser. With the password;
    an account without one signs in once more at a provider it is linked to and goes on to the new one from there
    (``linking``). Which of the two applies says the account, never the request: an empty password is a wrong one."""
    with store() as s:
        row = s.db.get(AccountRow, account.id)
        assert row is not None
        # The same brake as before start and return a braked sender links nothing.
        wait = brake.wait_seconds(_brake_key(request))
        if wait:
            raise error("too_many_attempts", "Too many attempts. Try again later.", 429, retry_after=wait)
        with_password = has_password(row)
        if with_password:
            reauth_guard(request, row)
            if not accounts.check_password(row, payload.password):
                reauth_failed(request, s.db, row)
                raise error("wrong_password", "The password is wrong.", 401)
            reauth_succeeded(request, s.db, row)
        try:
            target = await linking.start(s, slug, request_base=_base(request), account_id=row.id,
                                         password_checked=with_password)
        except OidcError as exc:
            raise error(exc.code, exc.message, 409) from exc
    cookie = target.cookie
    response.set_cookie(cookie.name, cookie.value, max_age=cookie.max_age, path=cookie.path,
                        httponly=True, samesite="lax", secure=cookie.secure or secure_cookie(request))
    logger.info("Account starts linking to provider %s name=%s", slug, account.name)
    return {"url": target.location}


@router.delete("/{slug}/link", status_code=204, summary="Unlink the own account from a provider")
def unlink(slug: Annotated[str, Path(max_length=40)], account: Account) -> None:
    with store() as s:
        entry = s.provider_by_slug(slug)
        if entry is None:
            raise error("oidc_not_configured", "This provider is not set up.", 404)
        try:
            oidc_accounts.unlink(s, account.id, entry.id)
        except OidcError as exc:
            raise error(exc.code, exc.message, 409) from exc


class TakeAddressIn(BaseModel):
    #: The own password (an account without one: a fresh sign-in at its provider).
    password: str = Field(default="", max_length=200)


@router.post("/me/address", summary="Take the address a provider knows the own account by")
def take_offered_address(
    request: Request, account: Account, db: DbSession, payload: TakeAddressIn | None = None
) -> dict[str, Any]:
    """A change of address through the shared account module (``profiles.take_offered_email``): with the own
    password, and with a mail server the address waits for its link."""
    from ..services import kontenpost
    from ..services.konten_store import KontenStore, offered
    from ..vendor import nexkonten
    from ..vendor.nexkonten import profiles

    row = db.get(AccountRow, account.id)
    assert row is not None
    if not offered(row):
        raise error("no_offer", "There is no address to take.", 409)
    try:
        fresh = confirmed_without_password(request, db, row)
        changed = profiles.take_offered_email(KontenStore(db), row.id, password=payload.password if payload else "",
                                              actor_confirmed=fresh, mail=kontenpost.can_mail(db))
    except nexkonten.AccountError as exc:
        db.rollback()
        raise auth_router.fail(exc) from exc
    kontenpost.send_later(changed.mail)
    kontenpost.send_later(changed.notice)
    logger.info("Account took its provider's address name=%s", row.name)
    db.refresh(row)
    return auth_router.account_view(row)


@router.delete("/me/address", status_code=204, summary="Do not offer the provider's address any more")
def decline_offered_address(account: Account, db: DbSession) -> None:
    from ..services.konten_store import KontenStore
    from ..vendor.nexkonten import profiles

    profiles.dismiss_offered_email(KontenStore(db), account.id)


@router.delete("/admin/accounts/{account_id}/links/{provider_id}", status_code=204,
               summary="Operator: unlink an account from a provider (with the own password)")
def operator_unlink(
    account_id: Annotated[int, Path(ge=1)],
    provider_id: Annotated[int, Path(ge=1)],
    payload: OperatorConfirmIn,
    request: Request,
    operator: OperatorAccount,
) -> None:
    with store() as s:
        confirm_operator(request, s.db, operator, payload.current_password)
        entry = s.get_provider(provider_id)
        target = s.db.get(AccountRow, account_id)
        if target is None or entry is None:
            raise error("not_found", "Not found.", 404)
        try:
            removed = oidc_accounts.unlink(s, account_id, provider_id)
        except OidcError as exc:
            raise error(exc.code, exc.message, 409) from exc
        if not removed:
            raise error("not_found", "Not found.", 404)
        if account_id != operator.id:
            # Never unseen: the person hears of it on their devices and by mail.
            notices.provider_unlinked(target, operator.name, entry.label)
    logger.warning("Operator unlinked account %s from provider %s by=%s", account_id, provider_id, operator.name)


# --- authentik ---------------------------------------------------------------------------------------------------


@router.post("/authentik/setup", summary="Set up provider and application in authentik with a one-time token")
async def authentik_setup(payload: SetupIn, operator: OperatorAccount, request: Request) -> dict[str, Any]:
    # Always 200 with the steps that ran, a failed one included: the page says why in the operator's language.
    logger.info("authentik setup started by=%s", operator.name)
    with store() as s:
        result = await authentik.setup(
            s, payload.url, payload.token, _base(request), confirm_issuer_change=payload.confirm_issuer_change,
            public_url=payload.public_url, headers=request.headers,
        )
    return result.as_dict()


@router.get("/authentik/address", summary="What the authentik card shows about the public address")
def authentik_address(_operator: OperatorAccount, request: Request) -> dict[str, Any]:
    with store() as s:
        return authentik.address_view(s, _base(request), request.headers)


@router.post("/authentik/address", summary="Save the public address, asking first when it changes what authentik knows")
def authentik_save_address(payload: AddressIn, operator: OperatorAccount, request: Request) -> dict[str, Any]:
    with store() as s:
        try:
            view = authentik.save_public_url(s, payload.public_url, _base(request), confirm=payload.confirm)
        except ValueError as exc:
            raise error("public_url_invalid", "This is not an address nexdiary can use.", 422) from exc
        except authentik.PublicUrlChange as asked:
            raise error("public_url_change", "The address changes what authentik knows.", 409,
                        **asked.question) from asked
        except authentik.PublicUrlNotKept as exc:
            raise error("public_url_needed", "The address could not be stored.", 409) from exc
    logger.info("Public address saved from the authentik card by=%s", operator.name)
    return view


@router.get("/authentik/blueprint", summary="Download a blueprint that creates the same objects in authentik")
def authentik_blueprint(_operator: OperatorAccount, request: Request) -> Response:
    with store() as s:
        try:
            text = authentik.blueprint(authentik.blueprint_redirect(s, _base(request)))
        except authentik.PublicUrlNeeded as exc:
            raise error("public_url_needed", "Set the public address of nexdiary first.", 409) from exc
    return Response(content=text, media_type="application/yaml",
                    headers={"Content-Disposition": f'attachment; filename="{authentik.blueprint_filename()}"'})
