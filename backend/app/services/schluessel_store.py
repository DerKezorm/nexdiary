"""nexdiary's side of the shared key module ``schluessel`` (``vendor/nexschluessel``, bauplaene/schluessel 1.0.0): the
configuration of nexdiary's API tokens and a ``Store`` over its own table ``api_tokens``.

Nothing moves: every token stays as it is (``nxa_`` and its SHA-256, its level ``read``, its end), and the routes of
before (``/api/api-tokens``, ``/api/admin/api-tokens``) keep answering in their forms, through the module's functions
(``routers/apitokens.py``). A token's **name stays sealed**
with its owner's data key (``services/apitokens.py``): the module's lists for the owner open it, the operator's overview
names the account and never what the token is called. A token is still checked by nexdiary itself when it is used
(``apitokens.authenticate``: the brake per token, the second factor the account owes); the module only manages.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Account, ApiToken
from ..vendor.nexschluessel import AppConfig, KeyKind
from ..vendor.nexschluessel.model import Area, Holder, Key, KeyChange, NewKey
from . import apitokens, settings_service, totp, vault

#: nexdiary's keys: reading only, ending after 30, 90, 365 days or never (never from the start, as before), 20 per
#: account; the operator's switch "API tokens" (``api_tokens_allowed``, off from the start).
CONFIG = AppConfig(
    app_name="nexdiary",
    kinds=(KeyKind(id="api", prefix=apitokens.TOKEN_PREFIX, rights=("read",), default_days=None,
                   max_keys=apitokens.MAX_TOKENS),),
    switches=("api",),
    error_status={"api_off": 401},
)

#: The operator's switches under nexdiary's names.
SWITCHES = {"api": "api_tokens_allowed"}


def _aware(moment: datetime | None) -> datetime | None:
    from datetime import UTC

    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


class SchluesselStore:
    """``nexschluessel.Store`` over ``api_tokens``, inside one session."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _key(self, row: ApiToken, *, named: bool) -> Key:
        return Key(
            id=row.id,
            account_id=row.account_id,
            kind="api",
            name=apitokens.name_of(row) if named else None,
            right=row.level if row.level in apitokens.LEVELS else "read",
            prefix=row.prefix,
            created_at=_aware(row.created_at),
            last_used_at=_aware(row.last_used_at),
            expires_at=_aware(row.expires_at),
            blocked_at=_aware(row.blocked_at),
        )

    def keys_of(self, account_id: object) -> list[Key]:
        rows = self.db.scalars(select(ApiToken).where(ApiToken.account_id == int(account_id))  # type: ignore[call-overload]
                               .order_by(ApiToken.id.desc())).all()
        return [self._key(row, named=True) for row in rows]

    def all_keys(self) -> list[Key]:
        rows = self.db.scalars(select(ApiToken).order_by(ApiToken.account_id, ApiToken.id)).all()
        # The operator never reads what a person called a token: the name stays sealed (``None``).
        return [self._key(row, named=False) for row in rows]

    def key(self, key_id: object) -> Key | None:
        row = self.db.get(ApiToken, int(key_id))  # type: ignore[call-overload]
        return self._key(row, named=True) if row is not None else None

    def key_by_hash(self, token_hash: str) -> Key | None:
        row = self.db.scalar(select(ApiToken).where(ApiToken.token_hash == token_hash))
        return self._key(row, named=False) if row is not None else None

    def add_key(self, new: NewKey) -> Key:
        # The data key before anything is written: making it takes a session of its own, which would wait for ours.
        dek = vault.dek_for(int(new.account_id))  # type: ignore[call-overload]
        row = ApiToken(account_id=int(new.account_id), name="", level=new.right,  # type: ignore[call-overload]
                       token_hash=new.token_hash, prefix=new.prefix, created_at=new.created_at,
                       expires_at=new.expires_at)
        self.db.add(row)
        self.db.flush()
        row.name_enc = vault.seal_text(dek, new.name or "API", apitokens.bound(row))
        self.db.flush()
        return self._key(row, named=True)

    def change_key(self, key_id: object, change: KeyChange) -> Key:
        row = self.db.get(ApiToken, int(key_id))  # type: ignore[call-overload]
        assert row is not None
        if change.name is not None:
            dek = vault.dek_of(row.account_id)
            row.name_enc = vault.seal_text(dek, change.name or "API", apitokens.bound(row))
            row.name = ""
        if change.right is not None:
            row.level = change.right
        self.db.flush()
        return self._key(row, named=True)

    def remove_key(self, key_id: object) -> None:
        row = self.db.get(ApiToken, int(key_id))  # type: ignore[call-overload]
        if row is not None:
            self.db.delete(row)
            self.db.flush()

    def set_blocked(self, key_id: object, when: datetime | None) -> None:
        row = self.db.get(ApiToken, int(key_id))  # type: ignore[call-overload]
        if row is not None:
            row.blocked_at = when
            self.db.flush()

    def touch(self, key_id: object, when: datetime) -> None:
        row = self.db.get(ApiToken, int(key_id))  # type: ignore[call-overload]
        if row is not None:
            row.last_used_at = when
            self.db.flush()

    def holder(self, account_id: object) -> Holder | None:
        row = self.db.get(Account, int(account_id))  # type: ignore[call-overload]
        if row is None:
            return None
        return Holder(id=row.id, name=row.name, display_name=row.display_name or "", out=row.out)

    def areas_of(self, account_id: object, kind: str) -> list[Area]:
        return []

    def keys_wait(self, account_id: object) -> bool:
        """The operator requires a second factor the account has not set up: its tokens wait like its sessions."""
        row = self.db.get(Account, int(account_id))  # type: ignore[call-overload]
        return row is not None and totp.factor_missing(self.db, row)

    def switch(self, name: str) -> bool:
        return bool(settings_service.get(self.db, SWITCHES[name]))

    def set_switch(self, name: str, on: bool) -> None:
        settings_service.save(self.db, {SWITCHES[name]: bool(on)}, commit=False)

    def commit(self) -> None:
        self.db.commit()

    def rollback(self) -> None:
        self.db.rollback()
