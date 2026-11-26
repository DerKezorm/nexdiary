"""AI tools (MCP) for the own diary: the routes of the shared module mcp (``vendor/nexmcp``, plan "MCP-Modul").

``POST /api/mcp`` for programs with a key (MCP key ``nxdm_`` or a program's access token), OAuth for programs under
``/api/oauth`` (register, token, revoke; the consent at ``/oauth/authorize`` with a real sign-in), the metadata under
``/.well-known``, and for the person and the operator ``/api/connections/mcp`` (rights per tool, requests, the
operator's settings). Closed until the operator switches "MCP-Zugang" on (404 while off, as an app new to MCP).
The session cookie counts for nothing at ``/api/mcp``; the middleware lets the program routes through without a tab.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from fastapi import Request

from ..db import SessionLocal
from ..deps import DbSession, client_ip, require_account, require_operator
from ..errors import error
from ..services import notices, settings_service
from ..services.mcp_store import CONFIG, McpStore
from ..vendor.nexmcp import api
from ..vendor.nexmcp.errors import McpRefused


def _store(db: DbSession) -> Iterator[McpStore]:
    yield McpStore(db)


def _address(request: Request) -> str:
    with SessionLocal() as db:
        public = settings_service.public_url(db)
    return public or str(request.base_url).rstrip("/")


def notify(event: str, request: Any) -> None:
    """MCP decision 14: nexdiary has no bell; a request waiting for the person goes to the person's browsers by push."""
    if event == "waiting":
        notices.mcp_waiting(int(request.account_id), int(request.id), str(request.key_name), str(request.tool))


def _refused(refusal: McpRefused) -> Exception:
    return error(refusal.code, refusal.message, refusal.status, **refusal.details)


router = api.router(config=CONFIG, store=_store, account=require_account, operator=require_operator,
                    address=_address, sender=client_ip, prefix="/api/connections/mcp", error=_refused,
                    notify=lambda event, request: notify(event, request))
