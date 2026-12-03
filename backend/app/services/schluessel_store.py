"""nexdiary's side of the shared key module ``schluessel`` (``vendor/nexschluessel``, bauplaene/schluessel 1.1.0): the
configuration of nexdiary's keys and a ``Store`` over its own tables ``api_tokens`` and ``mcp_keys``.

Nothing moves: every API token stays as it is (``nxa_`` and its SHA-256, its level ``read``, its end), and the routes
of before (``/api/api-tokens``, ``/api/admin/api-tokens``) keep answering in their forms, through the module's
functions (``routers/apitokens.py``). A key's **name stays sealed** with its owner's data key
(``services/apitokens.py``): the module's lists for the owner open it, the operator's overview names the account and
never what the key is called. An API token is still checked by nexdiary itself when it is used
(``apitokens.authenticate``: the brake per token, the second factor the account owes); the module only manages.

**MCP keys** (the shared module mcp, plan "MCP-Modul", decisions 6, 9, 10): made by hand (``nxdm_``, levels ``read``
and ``write``, the extra ``entries``, "Einträge lesen", off from the start) or by a program that connected itself by
OAuth (its access token ``nxdm_`` too). They live in ``mcp_keys``, never in ``api_tokens``: the version before reads
every row there as an API token. To tell both tables' rows apart by one number, an MCP key's id as the module sees it
is ``MCP_IDS`` plus its row's id (``public_id``); no API token reaches that number.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Account, ApiToken, McpKey, McpSpent, McpToolRight
from ..vendor.nexschluessel import AppConfig, KeyKind
from ..vendor.nexschluessel.model import Area, Holder, Key, KeyChange, NewKey
from . import apitokens, settings_service, totp, vault

#: The start of an MCP key and of a program's access token.
MCP_PREFIX = "nxdm_"
#: "Einträge lesen" (decision 9): only with it a key reads days, notes, values and searches; off from the start.
ENTRIES = "entries"
#: Where the ids of MCP keys begin, as the module sees them (``public_id``).
MCP_IDS = 10**12

#: nexdiary's keys. API keys: reading only, ending after 30, 90, 365 days or never (never from the start, as before), 20
#: per account; the operator's switch "API tokens" (``api_tokens_allowed``, off from the start). MCP keys: reading or
#: writing notes, the extra "Einträge lesen", never ending unless chosen; the operator's switch "MCP-Zugang"
#: (``mcp_enabled``, off from the start, decision 5); programs connect by OAuth.
CONFIG = AppConfig(
    app_name="nexdiary",
    kinds=(
        KeyKind(id="api", prefix=apitokens.TOKEN_PREFIX, rights=("read",), default_days=None,
                max_keys=apitokens.MAX_TOKENS),
        KeyKind(id="mcp", prefix=MCP_PREFIX, rights=("read", "write"), options=(ENTRIES,), default_days=None,
                switch="mcp", programs_count=True),
    ),
    switches=("api", "mcp", "app", "pairing"),
    programs=True,
    mcp_path="/api/mcp",
    error_status={"api_off": 401},
)

#: The operator's switches under nexdiary's names; ``app`` ("iPhone-App erlauben") and ``pairing`` ("Neue Geräte
#: verbinden") are the ones the module geraete reads (``services/geraete.SETTINGS``), both on from the start.
SWITCHES = {"api": "api_tokens_allowed", "mcp": "mcp_enabled", "app": "app_enabled", "pairing": "app_pairing_allowed"}


def _aware(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def public_id(row: McpKey) -> int:
    return MCP_IDS + row.id


def is_mcp(key_id: object) -> bool:
    try:
        return int(key_id) >= MCP_IDS  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return False


def mcp_bound(row: McpKey) -> bytes:
    """What the name of an MCP key is sealed to: its owner, the table, the column, the row."""
    return vault.aad(row.account_id, "mcp_keys", "name_enc", str(row.id))


def extras_of(row: McpKey) -> dict[str, bool]:
    try:
        stored = json.loads(row.extras or "{}")
    except ValueError:
        stored = {}
    return {ENTRIES: bool(stored.get(ENTRIES))} if isinstance(stored, dict) else {ENTRIES: False}


class SchluesselStore:
    """``nexschluessel.Store`` over ``api_tokens`` and ``mcp_keys``, inside one session."""

    def __init__(self, db: Session) -> None:
        self.db = db

    # --- the rows ----------------------------------------------------------------------------------------------------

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

    def mcp_name(self, row: McpKey) -> str:
        """A key's name for its owner: a program's as it registered; a key made by hand opened with the owner's key
        (empty when it does not open, never a guess)."""
        if row.name_enc is None:
            return row.name
        try:
            return vault.open_text(vault.dek_of(row.account_id), row.name_enc, mcp_bound(row))
        except vault.SealError:
            return ""

    def _mcp(self, row: McpKey, *, named: bool) -> Key:
        return Key(
            id=public_id(row),
            account_id=row.account_id,
            kind="mcp",
            name=self.mcp_name(row) if named else None,
            right=row.level if row.level in ("read", "write") else "read",
            prefix=row.prefix,
            created_at=_aware(row.created_at),
            last_used_at=_aware(row.last_used_at),
            expires_at=_aware(row.expires_at),
            blocked_at=_aware(row.blocked_at),
            options=extras_of(row),
            program=row.client_id is not None,
        )

    def mcp_row(self, key_id: object) -> McpKey | None:
        if not is_mcp(key_id):
            return None
        return self.db.get(McpKey, int(key_id) - MCP_IDS)  # type: ignore[call-overload]

    def _token_row(self, key_id: object) -> ApiToken | None:
        if is_mcp(key_id):
            return None
        return self.db.get(ApiToken, int(key_id))  # type: ignore[call-overload]

    # --- schluessel's Store ------------------------------------------------------------------------------------------

    def keys_of(self, account_id: object) -> list[Key]:
        rows = self.db.scalars(select(ApiToken).where(ApiToken.account_id == int(account_id))  # type: ignore[call-overload]
                               .order_by(ApiToken.id.desc())).all()
        mcp = self.db.scalars(select(McpKey).where(McpKey.account_id == int(account_id))  # type: ignore[call-overload]
                              .order_by(McpKey.id.desc())).all()
        return [self._key(row, named=True) for row in rows] + [self._mcp(row, named=True) for row in mcp]

    def all_keys(self) -> list[Key]:
        rows = self.db.scalars(select(ApiToken).order_by(ApiToken.account_id, ApiToken.id)).all()
        mcp = self.db.scalars(select(McpKey).order_by(McpKey.account_id, McpKey.id)).all()
        # The operator never reads what a person called a key: the name stays sealed (``None``).
        return [self._key(row, named=False) for row in rows] + [self._mcp(row, named=False) for row in mcp]

    def key(self, key_id: object) -> Key | None:
        found = self.mcp_row(key_id)
        if found is not None:
            return self._mcp(found, named=True)
        row = self._token_row(key_id)
        return self._key(row, named=True) if row is not None else None

    def key_by_hash(self, token_hash: str) -> Key | None:
        row = self.db.scalar(select(ApiToken).where(ApiToken.token_hash == token_hash))
        if row is not None:
            return self._key(row, named=False)
        found = self.db.scalar(select(McpKey).where(McpKey.token_hash == token_hash))
        return self._mcp(found, named=False) if found is not None else None

    def add_key(self, new: NewKey) -> Key:
        # The data key before anything is written: making it takes a session of its own, which would wait for ours.
        dek = vault.dek_for(int(new.account_id))  # type: ignore[call-overload]
        if new.kind == "mcp":
            found = McpKey(account_id=int(new.account_id), name="", level=new.right,  # type: ignore[call-overload]
                           token_hash=new.token_hash, prefix=new.prefix, created_at=new.created_at,
                           expires_at=new.expires_at, extras=json.dumps({ENTRIES: bool(new.options.get(ENTRIES))}))
            self.db.add(found)
            self.db.flush()
            found.name_enc = vault.seal_text(dek, new.name or "MCP", mcp_bound(found))
            self.db.flush()
            return self._mcp(found, named=True)
        row = ApiToken(account_id=int(new.account_id), name="", level=new.right,  # type: ignore[call-overload]
                       token_hash=new.token_hash, prefix=new.prefix, created_at=new.created_at,
                       expires_at=new.expires_at)
        self.db.add(row)
        self.db.flush()
        row.name_enc = vault.seal_text(dek, new.name or "API", apitokens.bound(row))
        self.db.flush()
        return self._key(row, named=True)

    def change_key(self, key_id: object, change: KeyChange) -> Key:
        found = self.mcp_row(key_id)
        if found is not None:
            if change.name is not None:
                found.name_enc = vault.seal_text(vault.dek_of(found.account_id), change.name or "MCP",
                                                 mcp_bound(found))
                found.name = ""
            if change.right is not None:
                found.level = change.right
            if change.options is not None and ENTRIES in change.options:
                found.extras = json.dumps({ENTRIES: bool(change.options[ENTRIES])})
            self.db.flush()
            return self._mcp(found, named=True)
        row = self._token_row(key_id)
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
        found = self.mcp_row(key_id)
        if found is not None:
            self.end_program(key_id)
            return
        row = self._token_row(key_id)
        if row is not None:
            self.db.delete(row)
            self.db.flush()

    def end_program(self, key_id: object) -> None:
        """An MCP key or a program goes, with what was remembered of it (spent tokens, rights per tool)."""
        found = self.mcp_row(key_id)
        self.db.query(McpSpent).filter(McpSpent.key_id == int(key_id)).delete()  # type: ignore[call-overload]
        self.db.query(McpToolRight).filter(McpToolRight.key_id == int(key_id)).delete()  # type: ignore[call-overload]
        if found is not None:
            self.db.delete(found)
        self.db.flush()

    def set_blocked(self, key_id: object, when: datetime | None) -> None:
        row = self.mcp_row(key_id) or self._token_row(key_id)
        if row is not None:
            row.blocked_at = when
            self.db.flush()

    def touch(self, key_id: object, when: datetime) -> None:
        row = self.mcp_row(key_id) or self._token_row(key_id)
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
        """The operator requires a second factor the account has not set up: its keys wait like its sessions."""
        row = self.db.get(Account, int(account_id))  # type: ignore[call-overload]
        return row is not None and totp.factor_missing(self.db, row)

    def ai_allowed(self, account_id: object) -> bool:
        """"KI erlaubt" of the account (decision 10): without it no MCP key is made and its MCP keys and programs
        rest; API keys stay as they are."""
        from ..vendor.nexki import chain
        from .ki_store import KiStore

        return chain.for_programs(KiStore(self.db), account_id)

    def count_mcp(self, account_id: object) -> int:
        return int(self.db.scalar(select(func.count()).select_from(McpKey)
                                  .where(McpKey.account_id == int(account_id))) or 0)  # type: ignore[call-overload]

    def switch(self, name: str) -> bool:
        return bool(settings_service.get(self.db, SWITCHES[name]))

    def set_switch(self, name: str, on: bool) -> None:
        settings_service.save(self.db, {SWITCHES[name]: bool(on)}, commit=False)

    def commit(self) -> None:
        self.db.commit()

    def rollback(self) -> None:
        self.db.rollback()


__all__ = ["CONFIG", "ENTRIES", "MCP_IDS", "MCP_PREFIX", "SWITCHES", "SchluesselStore", "extras_of",
           "is_mcp", "mcp_bound", "public_id"]
