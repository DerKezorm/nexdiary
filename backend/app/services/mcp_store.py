"""nexdiary's side of the shared module mcp (``vendor/nexmcp``, plan "MCP-Modul"): its configuration and a ``Store``
over its own tables (``mcp_keys``, ``mcp_clients``, ``mcp_codes``, ``mcp_spent``, ``mcp_tool_rights``,
``mcp_requests``), on top of the key store (``services/schluessel_store.py``), so one class serves both modules.

What nexdiary decides on top of the module:

- A key is checked by the key module (``nexschluessel.authenticate``) and then as nexdiary checks every way in: the
  account neither blocked, deleted nor locked after wrong passwords, no second factor owed. Its data key is made here
  if the account has none yet, before anything else of the request writes (it takes a session of its own).
- "KI erlaubt" (decision 10) holds for AI tools too: without it the account's MCP keys and programs rest.
- What a person wrote stays sealed in the database: a request's arguments, its key's name, its line and its answer are
  sealed with the account's data key (``body_enc``, ``result_enc``), bound to the request.
- MCP is off from the start (``mcp_enabled``, decision 5); nexdiary never had it, so there is nothing to keep on.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select

from .. import __version__
from ..models import Account, McpClient, McpCode, McpKey, McpRequest, McpSpent, McpToolRight
from ..vendor import nexmcp
from ..vendor.nexmcp import Caller, Client, Code, Grant, Program
from ..vendor.nexmcp import Request as Asked
from ..vendor.nexschluessel import KeyRefused, authenticate
from . import settings_service, totp, vault
from .mcp_tools import INSTRUCTIONS, TOOLS
from .schluessel_store import CONFIG as KEYS
from .schluessel_store import ENTRIES, MCP_IDS, MCP_PREFIX, SchluesselStore, extras_of, public_id

#: nexdiary's MCP (decisions 1, 5, 9): levels read and write, the extra "Einträge lesen", off from the start and 404
#: while off (a new app to MCP), programs by OAuth under ``/api/oauth`` with the consent page ``/oauth/authorize``.
CONFIG = nexmcp.AppConfig(
    app_name="nexdiary",
    version=__version__,
    instructions=INSTRUCTIONS,
    tools=TOOLS,
    levels=("read", "write"),
    extras=(ENTRIES,),
    access_prefix=MCP_PREFIX,
    refresh_prefix="nxdr_",
    code_prefix="nxdc_",
    oauth_prefix="/api/oauth",
    consent_path="/oauth/authorize",
)

#: The module's settings under nexdiary's names in the settings table.
SETTINGS = {"programs": "mcp_programs", "max_level": "mcp_max_level", "blocked_tools": "mcp_blocked_tools"}


def _aware(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _request_bound(account_id: int, request_id: int, column: str) -> bytes:
    return vault.aad(account_id, "mcp_requests", column, str(request_id))


class McpStore(SchluesselStore):
    """``nexschluessel.Store`` and ``nexmcp.Store`` over one session."""

    # --- who calls ---------------------------------------------------------------------------------------------------

    def _account(self, account_id: object) -> Account | None:
        return self.db.get(Account, int(account_id))  # type: ignore[call-overload]

    def account_may(self, account_id: object) -> bool:
        """Signed in now it could: not blocked, deleted or locked after wrong passwords, no second factor owed."""
        row = self._account(account_id)
        if row is None or row.out:
            return False
        locked = _aware(row.locked_until)
        if locked is not None and locked > datetime.now(UTC):
            return False
        return not totp.factor_missing(self.db, row)

    def _caller(self, row: McpKey, *, ai: bool) -> Caller | None:
        account = self._account(row.account_id)
        if account is None:
            return None
        rights = self.key_rights(public_id(row))
        name = self.mcp_name(row)
        holder = (account.id, account.name, account.role)
        self.db.expunge(account)
        return Caller(
            key_id=public_id(row),
            key_name=name,
            account_id=holder[0],
            account_name=holder[1],
            level=row.level if row.level in CONFIG.levels else CONFIG.levels[0],
            areas=None,
            options={key: on for key, on in extras_of(row).items() if on},
            rights=rights,
            program=row.client_id is not None,
            admin=holder[2] == "operator",
            ai_allowed=ai,
            account=account,
        )

    def caller(self, token: str) -> Caller | None:
        if not token.startswith(MCP_PREFIX):
            return None
        try:
            found = authenticate(self, KEYS, token, ("mcp",))
        except KeyRefused as refusal:
            if refusal.code != "ai_rests":
                return None
            key = self.key_by_hash(_digest(token))
            row = self.mcp_row(key.id) if key is not None else None
            if row is None or not self.account_may(row.account_id):
                return None
            return self._caller(row, ai=False)
        row = self.mcp_row(found.key.id)
        if row is None or not self.account_may(row.account_id):
            return None
        # The data key now, before the request writes anything (making one takes a session of its own).
        vault.dek_for(row.account_id)
        return self._caller(row, ai=True)

    def caller_of_key(self, key_id: object) -> Caller | None:
        row = self.mcp_row(key_id)
        if row is None or row.blocked_at is not None or not self.account_may(row.account_id):
            return None
        return self._caller(row, ai=self.ai_allowed(row.account_id))

    def count_keys(self, account_id: object) -> int:
        return self.count_mcp(account_id)

    def key_areas(self, account_id: object) -> list[dict[str, Any]]:
        return []

    # --- settings ----------------------------------------------------------------------------------------------------

    def mcp_on(self) -> bool:
        return self.switch("mcp")

    def setting(self, name: str) -> Any:
        return settings_service.get(self.db, SETTINGS[name])

    def set_setting(self, name: str, value: Any) -> None:
        settings_service.save(self.db, {SETTINGS[name]: value}, commit=False)

    def key_rights(self, key_id: object) -> dict[str, str]:
        rows = self.db.scalars(select(McpToolRight).where(McpToolRight.key_id == int(key_id)))  # type: ignore[call-overload]
        return {row.tool: row.value for row in rows}

    def set_key_rights(self, key_id: object, rights: dict[str, str]) -> None:
        self.db.query(McpToolRight).filter(McpToolRight.key_id == int(key_id)).delete()  # type: ignore[call-overload]
        for tool, value in rights.items():
            self.db.add(McpToolRight(key_id=int(key_id), tool=tool, value=value))  # type: ignore[call-overload]
        self.db.flush()

    # --- programs (OAuth) --------------------------------------------------------------------------------------------

    def _client(self, row: McpClient) -> Client:
        in_use = self.db.scalar(select(McpKey.id).where(McpKey.client_id == row.id).limit(1)) is not None
        return Client(id=row.id, name=row.name, redirect_uris=tuple(json.loads(row.redirect_uris)),
                      created_at=_aware(row.created_at) or datetime.now(UTC),
                      last_used_at=_aware(row.last_used_at), in_use=in_use)

    def add_client(self, client: Client) -> None:
        self.db.add(McpClient(id=client.id, name=client.name, redirect_uris=json.dumps(list(client.redirect_uris)),
                              created_at=client.created_at))
        self.db.flush()

    def client(self, client_id: str) -> Client | None:
        row = self.db.get(McpClient, client_id)
        return None if row is None else self._client(row)

    def clients(self) -> list[Client]:
        return [self._client(row) for row in self.db.scalars(select(McpClient))]

    def remove_client(self, client_id: str) -> None:
        row = self.db.get(McpClient, client_id)
        if row is not None:
            self.db.delete(row)
            self.db.flush()

    def touch_client(self, client_id: str, when: datetime) -> None:
        row = self.db.get(McpClient, client_id)
        if row is not None:
            row.last_used_at = when
            self.db.flush()

    def add_code(self, code: Code) -> None:
        self.db.add(McpCode(code_hash=code.code_hash, client_id=code.client_id, account_id=int(code.account_id),  # type: ignore[call-overload]
                            redirect_uri=code.redirect_uri, challenge=code.challenge, level=code.level,
                            extras=json.dumps(code.options), resource=code.resource, expires_at=code.expires_at))
        self.db.flush()

    def take_code(self, code_hash: str) -> Code | None:
        row = self.db.get(McpCode, code_hash)
        if row is None:
            return None
        gone = self.db.query(McpCode).filter(McpCode.code_hash == code_hash).delete()
        if gone != 1:
            return None
        return Code(code_hash=row.code_hash, client_id=row.client_id, account_id=row.account_id,
                    redirect_uri=row.redirect_uri, challenge=row.challenge, level=row.level, areas=None,
                    options=json.loads(row.extras or "{}"), expires_at=_aware(row.expires_at) or datetime.now(UTC),
                    resource=row.resource or "")

    def has_program(self, account_id: object, client_id: str) -> bool:
        return self.db.scalar(select(McpKey.id).where(McpKey.account_id == int(account_id),  # type: ignore[call-overload]
                                                       McpKey.client_id == client_id)) is not None

    def program_signed_in(self, account_id: object, client: Client, *, level: str, areas: Any,
                          options: dict[str, bool], grant: Grant, now: datetime) -> Any:
        row = self.db.scalar(select(McpKey).where(McpKey.account_id == int(account_id),  # type: ignore[call-overload]
                                                  McpKey.client_id == client.id))
        if row is None:
            row = McpKey(account_id=int(account_id), client_id=client.id, created_at=now)  # type: ignore[call-overload]
            self.db.add(row)
        row.name = client.name[:200]
        row.level = level
        row.extras = json.dumps({ENTRIES: bool(options.get(ENTRIES))})
        row.token_hash = grant.access_hash
        row.prefix = grant.access_prefix[:16]
        row.expires_at = grant.access_expires
        row.refresh_hash = grant.refresh_hash
        row.signed_in_at = now
        row.refreshed_at = now
        self.db.flush()
        return public_id(row)

    def _program(self, row: McpKey | None) -> Program | None:
        if row is None or row.client_id is None:
            return None
        signed = _aware(row.signed_in_at) or _aware(row.created_at) or datetime.now(UTC)
        return Program(key_id=public_id(row), account_id=row.account_id, client_id=row.client_id,
                       signed_in_at=signed, refreshed_at=_aware(row.refreshed_at) or signed)

    def program_by_refresh(self, refresh_hash: str) -> Program | None:
        return self._program(self.db.scalar(select(McpKey).where(McpKey.refresh_hash == refresh_hash,
                                                                  McpKey.client_id.is_not(None))))

    def program_of_token(self, token_hash: str) -> Program | None:
        return self._program(self.db.scalar(select(McpKey).where(
            McpKey.client_id.is_not(None), (McpKey.refresh_hash == token_hash) | (McpKey.token_hash == token_hash))))

    def program_refreshed(self, key_id: object, grant: Grant, now: datetime) -> None:
        row = self.mcp_row(key_id)
        if row is None:
            return
        row.token_hash = grant.access_hash
        row.prefix = grant.access_prefix[:16]
        row.expires_at = grant.access_expires
        row.refresh_hash = grant.refresh_hash
        row.refreshed_at = now
        self.db.flush()

    def spend(self, key_id: object, token_hash: str, keep: int) -> None:
        found = self.db.get(McpSpent, token_hash)
        if found is None:
            self.db.add(McpSpent(token_hash=token_hash, key_id=int(key_id), spent_at=datetime.now(UTC)))  # type: ignore[call-overload]
        self.db.flush()
        rows = self.db.scalars(select(McpSpent).where(McpSpent.key_id == int(key_id))  # type: ignore[call-overload]
                               .order_by(McpSpent.spent_at.desc(), McpSpent.token_hash)).all()
        for old in rows[keep:]:
            self.db.delete(old)
        self.db.flush()

    def spent_by(self, token_hash: str) -> Any:
        found = self.db.get(McpSpent, token_hash)
        return None if found is None else found.key_id

    # --- requests ----------------------------------------------------------------------------------------------------

    def _asked(self, row: McpRequest | None) -> Asked | None:
        if row is None:
            return None
        body: dict[str, Any] = {}
        result: str | None = None
        try:
            dek = vault.dek_of(row.account_id)
            if row.body_enc is not None:
                body = vault.open_json(dek, row.body_enc, _request_bound(row.account_id, row.id, "body_enc"))
            if row.result_enc is not None:
                result = vault.open_text(dek, row.result_enc, _request_bound(row.account_id, row.id, "result_enc"))
        except vault.SealError:
            body, result = {}, None
        return Asked(
            id=row.id, account_id=row.account_id, key_id=row.key_id, key_name=str(body.get("key_name", "")),
            tool=row.tool, arguments=str(body.get("arguments", "{}")), digest=str(body.get("digest", "")),
            status=row.status, created_at=_aware(row.created_at) or datetime.now(UTC),
            expires_at=_aware(row.expires_at) or datetime.now(UTC), decided_at=_aware(row.decided_at),
            decided_by=row.decided_by or "", result=result, summary=str(body.get("summary", "")),
            dangerous=bool(row.dangerous),
        )

    def add_request(self, request: Asked) -> Asked:
        account_id = int(request.account_id)  # type: ignore[call-overload]
        dek = vault.dek_of(account_id)
        row = McpRequest(account_id=account_id, key_id=int(request.key_id), tool=request.tool,  # type: ignore[call-overload]
                         status=request.status, created_at=request.created_at, expires_at=request.expires_at,
                         dangerous=bool(request.dangerous))
        self.db.add(row)
        self.db.flush()
        row.body_enc = vault.seal_json(dek, {"key_name": request.key_name, "arguments": request.arguments,
                                             "digest": request.digest, "summary": request.summary},
                                       _request_bound(account_id, row.id, "body_enc"))
        self.db.flush()
        found = self._asked(row)
        assert found is not None
        return found

    def request(self, request_id: object) -> Asked | None:
        try:
            number = int(request_id)  # type: ignore[call-overload]
        except (TypeError, ValueError):
            return None
        return self._asked(self.db.get(McpRequest, number))

    def requests_of(self, account_id: object) -> list[Asked]:
        rows = self.db.scalars(select(McpRequest).where(McpRequest.account_id == int(account_id))  # type: ignore[call-overload]
                               .order_by(McpRequest.id.desc()))
        return [found for row in rows if (found := self._asked(row)) is not None]

    def count_waiting(self, account_id: object, key_id: object = None) -> int:
        query = select(func.count()).select_from(McpRequest).where(McpRequest.account_id == int(account_id),  # type: ignore[call-overload]
                                                                   McpRequest.status == "waiting")
        if key_id is not None:
            query = query.where(McpRequest.key_id == int(key_id))  # type: ignore[call-overload]
        return int(self.db.scalar(query) or 0)

    def claim(self, request_id: object, status: str, *, now: datetime, by: str = "") -> bool:
        changed = self.db.query(McpRequest).filter(
            McpRequest.id == int(request_id), McpRequest.status == "waiting",  # type: ignore[call-overload]
        ).update({"status": status, "decided_at": now, "decided_by": by[:200]})
        self.db.flush()
        return changed == 1

    def finish(self, request_id: object, status: str, result: str | None, now: datetime) -> None:
        row = self.db.get(McpRequest, int(request_id))  # type: ignore[call-overload]
        if row is None:
            return
        row.status = status
        row.decided_at = now
        row.result_enc = None if result is None else vault.seal_text(
            vault.dek_of(row.account_id), result, _request_bound(row.account_id, row.id, "result_enc"))
        self.db.flush()

    def expire(self, now: datetime) -> int:
        changed = self.db.query(McpRequest).filter(
            McpRequest.status == "waiting", McpRequest.expires_at <= now,
        ).update({"status": "expired", "decided_at": now})
        self.db.flush()
        return int(changed)


def _digest(token: str) -> str:
    from ..vendor.nexschluessel import digest

    return digest(token)


__all__ = ["CONFIG", "MCP_IDS", "SETTINGS", "McpStore"]
