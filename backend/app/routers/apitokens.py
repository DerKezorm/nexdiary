"""API tokens through the interface: an account's own (My account, Connections) and every token for the operator.

Only with a session: a token never makes, lists or deletes tokens (``require_account`` reads the session cookie).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Path
from pydantic import BaseModel, Field

from ..deps import Account, DbSession, OperatorAccount
from ..errors import error
from ..services import apitokens
from ..services.schluessel_store import CONFIG, SchluesselStore, is_mcp
from ..vendor.nexschluessel import keys
from ..vendor.nexschluessel.errors import KeyRefused
from ..vendor.nexschluessel.model import Key

logger = logging.getLogger("nexdiary.api")

router = APIRouter(prefix="/api", tags=["api tokens"])


class TokenOut(BaseModel):
    id: int
    name: str
    level: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None = None
    expires_at: datetime | None = None
    #: The operator blocked it: it answers like none, for good.
    blocked: bool = False


class TokensOut(BaseModel):
    allowed: bool
    tokens: list[TokenOut]
    #: The operator requires a second factor and this account with a password has none of its own (it came in through
    #: a provider that checks it): its tokens are made all the same, but work only once it sets one up.
    second_factor_pending: bool = False


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    #: Reading only, for now; the field stays so a later level fits in.
    level: str = Field(default="read", max_length=8)
    #: 30, 90 or 365; left out: never runs out.
    days: int | None = None


class MadeOut(BaseModel):
    token: TokenOut
    #: Shown once, never again.
    secret: str
    #: As in ``TokensOut``.
    second_factor_pending: bool = False


def _out(key: Key) -> TokenOut:
    return TokenOut(
        id=int(key.id),
        name=key.name or "",
        level=key.right,
        prefix=key.prefix,
        created_at=key.created_at,
        last_used_at=key.last_used_at,
        expires_at=key.expires_at,
        blocked=key.blocked_at is not None,
    )


#: The module's refusals under the codes and status of before (``too_many_tokens``, ``invalid_input``).
OLD_CODES = {"too_many_keys": ("too_many_tokens", 409), "not_found": ("not_found", 404)}


def _refused(exc: KeyRefused) -> Exception:
    code, status = OLD_CODES.get(exc.code, ("invalid_input", 422))
    return error(code, str(exc), status)


@router.get("/api-tokens", response_model=TokensOut, summary="The own API tokens")
def own_tokens(account: Account, db: DbSession) -> TokensOut:
    """The way of before, through the shared key module (``keys.listing`` over nexdiary's table), in its old form."""
    store = SchluesselStore(db)
    keys.listing(store, CONFIG, account.id)
    # Only API tokens, as before: MCP keys (since the shared module mcp) are no tokens of this way.
    found = sorted((key for key in store.keys_of(account.id) if key.kind == "api"), key=lambda key: int(key.id))
    return TokensOut(
        allowed=apitokens.allowed(db),
        tokens=[_out(key) for key in found],
        second_factor_pending=store.keys_wait(account.id),
    )


@router.post("/api-tokens", response_model=MadeOut, status_code=201, summary="Make an API token; shown once")
def make_token(body: TokenIn, account: Account, db: DbSession) -> MadeOut:
    if not apitokens.allowed(db):
        raise error("api_off", "The operator has not switched API keys on.", 403)
    if body.level not in apitokens.LEVELS or (body.days is not None and body.days not in apitokens.LIFETIMES):
        raise error("invalid_input", "No such level or lifetime.", 422)
    store = SchluesselStore(db)
    try:
        made = keys.make(store, CONFIG, account.id, kind="api", name=body.name, right=body.level, days=body.days)
    except KeyRefused as exc:
        raise _refused(exc) from exc
    logger.info("API token made token_id=%s level=%s days=%s", made.key.id, body.level, body.days or "never")
    return MadeOut(token=_out(made.key), secret=made.secret, second_factor_pending=store.keys_wait(account.id))


@router.delete("/api-tokens/{token_id}", status_code=204, summary="Delete an own API token")
def delete_token(token_id: Annotated[int, Path(ge=1)], account: Account, db: DbSession) -> None:
    if is_mcp(token_id):
        raise error("not_found", "Not found.", 404)
    try:
        keys.revoke(SchluesselStore(db), CONFIG, account.id, token_id)
    except KeyRefused as exc:
        raise _refused(exc) from exc
    logger.info("API token deleted token_id=%s", token_id)


# --- The operator ----------------------------------------------------------------------------------------------------


class AnyTokenOut(BaseModel):
    """No name: what a person calls their token is theirs (sealed with their data key)."""

    id: int
    account: str
    level: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None = None
    expires_at: datetime | None = None
    blocked: bool = False


@router.get("/admin/api-tokens", response_model=list[AnyTokenOut], summary="Every API token (operator)")
def every_token(_operator: OperatorAccount, db: DbSession) -> list[AnyTokenOut]:
    """Through the module's overview (``keys.overview``): the account and the first characters, never the name."""
    rows = [row for row in keys.overview(SchluesselStore(db), CONFIG) if row["kind"] == "api"]
    rows.sort(key=lambda row: (int(row["account"]["id"]), int(row["id"])))
    return [
        AnyTokenOut(
            id=row["id"],
            account=row["account"]["name"],
            level=row["right"],
            prefix="",  # the operator no longer sees the start of a key (schluessel, E36)
            created_at=row["created_at"],
            last_used_at=row["last_used_at"],
            expires_at=row["expires_at"],
            blocked=row["blocked"],
        )
        for row in rows
    ]


@router.post(
    "/admin/api-tokens/{token_id}/block",
    response_model=AnyTokenOut,
    summary="Block a token for good (operator); its account sees it blocked",
)
def block_token(token_id: Annotated[int, Path(ge=1)], _operator: OperatorAccount, db: DbSession) -> AnyTokenOut:
    if is_mcp(token_id):
        raise error("not_found", "Not found.", 404)
    try:
        row = keys.block(SchluesselStore(db), CONFIG, token_id)
    except KeyRefused as exc:
        raise _refused(exc) from exc
    logger.info("API token blocked by the operator token_id=%s", token_id)
    return AnyTokenOut(
        id=row["id"],
        account=row["account"]["name"],
        level=row["right"],
        prefix="",  # the operator no longer sees the start of a key (schluessel, E36)
        created_at=row["created_at"],
        last_used_at=row["last_used_at"],
        expires_at=row["expires_at"],
        blocked=True,
    )
