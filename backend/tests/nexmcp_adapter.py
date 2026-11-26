"""nexmcp contract tests: nexdiary's adapter (copied once from the module's template, now nexdiary's file).

The contract tests in ``backend/tests/nexmcp/`` run the module inside nexdiary: its configuration
(``services/mcp_store.py``: levels read and write, the extra "Einträge lesen", 404 while MCP is off), its tools
(``services/mcp_tools.py``), its store over its own tables, its routes (``routers/mcp.py``) with nexdiary's sessions
and its check of operators, MCP keys made through the key module under ``/api/connections``. The database is the one
of the test session (``tests/conftest.py`` empties it before every test).

nexdiary had no MCP before: no key or program of an older version to keep, MCP was never on (decision 5), so
``start_older`` is an installation of before, which is a fresh one here. ``foreign_call`` has nothing to name: a key
sees only its own account, and no tool takes anything of another person (no area, no id of somebody else's day): it
says ``None`` (mcp 1.1.2, M-16), and ``foreign_text`` is the day of the other account's note, which the other's
overview names and the owner's never. nexdiary's own tests hold the rest (``tests/test_mcp.py``: a day of another
person is not found, shared days, the family's answers, capsules).
"""

from __future__ import annotations

from typing import Any

from mcp_contract import LegacyKey, LegacyProgram, StandardAdapter

NAMES = {"owner": "owner", "other": "other", "operator": "tester"}
#: The day of the other account's note: only in its data, so its overview names it ("since") and the owner's never.
OTHER_DAY = "2026-11-17"


class Adapter(StandardAdapter):
    package = "app.vendor.nexmcp"
    keys_prefix = "/api/connections"
    prefix = "/api/connections/mcp"
    has_ai = True
    older_had_mcp_on = False

    def start(self) -> None:
        from app.db import SessionLocal
        from app.models import MEMBER, OPERATOR
        from app.routers import mcp as routes
        from app.services import diary, vault
        from tests.conftest import make_account

        # Every call of nexdiary's notify (MCP 14: a push where a request waits), as the contract reads it (1.1.1).
        self._heard: list[tuple[str, Any]] = []
        self._notify = routes.notify

        def heard(event: str, request: Any) -> None:
            self._heard.append((event, request.id))
            self._notify(event, request)

        routes.notify = heard
        self._clients: dict[str, Any] = {}
        self.ids: dict[str, int] = {}
        for role, name in NAMES.items():
            self.ids[role] = make_account(name, OPERATOR if role == "operator" else MEMBER).id
        for role, words, day in (("owner", "Milk and bread", "2026-11-20"), ("other", "Something of my own", OTHER_DAY)):
            account_id = self.ids[role]
            dek = vault.dek_for(account_id)
            with SessionLocal() as db:
                diary.add_note(db, account_id, dek, f"00000000-0000-4000-8000-00000000000{account_id}", day, words,
                               None)

    def start_older(self) -> None:
        self.start()

    def stop(self) -> None:
        from app.routers import mcp as routes

        routes.notify = self._notify
        for client in self._clients.values():
            client.close()

    def notified(self) -> list[tuple[str, Any]]:
        return list(self._heard)

    def change_arguments(self, request_id: Any, arguments: str) -> None:
        # The arguments are sealed with the account's data key: open the body, put other arguments in, seal it again
        # (as someone with the key and the database would).
        from app.db import SessionLocal
        from app.models import McpRequest
        from app.services import vault
        from app.services.mcp_store import _request_bound

        with SessionLocal() as db:
            row = db.get(McpRequest, int(request_id))
            assert row is not None and row.body_enc is not None
            dek = vault.dek_of(row.account_id)
            bound = _request_bound(row.account_id, row.id, "body_enc")
            body = vault.open_json(dek, row.body_enc, bound)
            body["arguments"] = arguments
            row.body_enc = vault.seal_json(dek, body, bound)
            db.commit()

    def client(self, role: str) -> Any:
        from app.db import SessionLocal
        from app.models import Account
        from tests.conftest import new_client

        if role not in self._clients:
            if role == "anonymous":
                # A program: no tab of nexdiary's pages (the guard lets only the routes of programs through without).
                from fastapi.testclient import TestClient

                from app.main import app

                self._clients[role] = TestClient(app, base_url="http://testserver")
            else:
                with SessionLocal() as db:
                    row = db.get(Account, self.ids[role])
                    db.expunge(row)
                self._clients[role] = new_client(row)
        return self._clients[role]

    def config(self) -> Any:
        from app.services.mcp_store import CONFIG

        return CONFIG

    def keys_config(self) -> Any:
        from app.services.schluessel_store import CONFIG

        return CONFIG

    def read_call(self) -> tuple[str, dict[str, Any]]:
        return "diary_overview", {}

    def change_call(self) -> tuple[str, dict[str, Any]]:
        return "add_note", {"text": "From the program"}

    def foreign_call(self) -> None:
        # A nexdiary key sees only its own account: no tool takes a name of anything of another person (M-16).
        return None

    def foreign_text(self) -> str:
        return OTHER_DAY

    def legacy_keys(self) -> list[LegacyKey]:
        return []

    def legacy_program(self) -> LegacyProgram | None:
        return None

    def _ai(self, account: str, on: bool) -> None:
        from app.db import SessionLocal
        from app.models import Account

        with SessionLocal() as db:
            row = db.get(Account, self.ids[account])
            row.ai_allowed = on
            db.commit()

    def take_ai(self, account: str = "owner") -> None:
        self._ai(account, False)

    def give_ai(self, account: str = "owner") -> None:
        self._ai(account, True)


__all__ = ["Adapter", "LegacyKey", "LegacyProgram"]
