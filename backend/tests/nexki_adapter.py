"""nexki contract tests: nexdiary's adapter (copied once from the module's template, now nexdiary's file).

The contract tests in ``backend/tests/nexki/`` run the module inside nexdiary: its configuration (``services/ai.py``
``CONFIG``: the tasks of writing a day up, the questions first, the looks back, the morning writing; 6 a minute and 60 a
day per person), its store over the settings of before (``services/ki_store.py``), its start (``settings.adopt`` in
``main.lifespan``), its routes. The button task is "Ausformulieren mit KI" through nexdiary's own route (a note of the
day with the text, then ``POST /api/ai/formulate``); the automatic one is the morning writing
(``ai.formulate(..., automatic=True)``, the way ``services/autowrite.py`` takes). The database is the one of the test
session (``tests/conftest.py`` empties it before every test).

The older form of nexdiary is ``shared``: the operator's service in ``ai_provider``/``ai_url``/``ai_model``/
``ai_key_enc`` (sealed with the server's secret, ``operator:ai-key``), no main switch.
"""

from __future__ import annotations

import uuid
from typing import Any

from ki_contract import StandardAdapter

NAMES = {"owner": "owner", "other": "other", "operator": "tester"}
DAY = "2026-10-06"


class Adapter(StandardAdapter):
    package = "app.vendor.nexki"
    server_prefix = "/api/server/ai"
    me_prefix = "/api/me/ai"
    older_forms = ("shared",)
    # nexdiary's own route ``POST /api/ai/formulate`` keeps its answers of 0.12.0 (E55, ki 0.1.1).
    old_codes = {"ai_off": (403, "ai_off"), "ai_day_used": (429, "ai_daily_limit")}  # noqa: RUF012 (read only)

    def _accounts(self) -> None:
        from app.models import MEMBER, OPERATOR
        from tests.conftest import make_account

        self._clients: dict[str, Any] = {}
        self.ids = {role: make_account(name, OPERATOR if role == "operator" else MEMBER).id
                    for role, name in NAMES.items()}

    def _start(self) -> None:
        """nexdiary's start on the data there is: ``main.lifespan`` runs ``_adopt_ai``."""
        from app.main import _adopt_ai
        from app.services import ai

        ai.forget()
        _adopt_ai()

    def start(self) -> None:
        self._accounts()
        self._start()

    def start_older(self, form: str, base: str, key: str) -> None:
        """As nexdiary 0.12.0 left it: a local model (``ai_provider`` ``local``) at ``base`` with its key sealed with
        the server's secret, no main switch, no way."""
        from app.db import SessionLocal
        from app.security import encrypt_secret
        from app.services import settings_service

        assert form == "shared"
        self._accounts()
        with SessionLocal() as db:
            settings_service.save(db, {"ai_provider": "local", "ai_url": base.rstrip("/") + "/", "ai_model": "plain",
                                       "ai_key_enc": encrypt_secret(key, "operator:ai-key")})
        self._start()

    def stop(self) -> None:
        for client in self._clients.values():
            client.close()

    def client(self, role: str) -> Any:
        from app.db import SessionLocal
        from app.models import Account
        from tests.conftest import new_client

        if role not in self._clients:
            if role == "anonymous":
                self._clients[role] = new_client()
            else:
                with SessionLocal() as db:
                    row = db.get(Account, self.ids[role])
                    db.expunge(row)
                self._clients[role] = new_client(row)
        return self._clients[role]

    def config(self) -> Any:
        from app.services import ai

        return ai.CONFIG

    def store(self) -> Any:
        from app.db import SessionLocal
        from app.services.ki_store import KiStore

        return KiStore(SessionLocal())

    def account_id(self, role: str) -> Any:
        return self.ids[role]

    def _note(self, role: str, text: str) -> None:
        from app.db import SessionLocal
        from app.services import diary, vault

        account_id = self.ids[role]
        with SessionLocal() as db:
            diary.add_note(db, account_id, vault.dek_for(account_id), str(uuid.uuid4()), DAY, text, None)

    def manual(self, role: str, text: str) -> Any:
        self._note(role, text)
        return self.client(role).post("/api/ai/formulate", json={"date": DAY, "length": "short"})

    def automatic(self, role: str, text: str) -> Any:
        """The morning writing: the operator opened it; a refusal comes back in the module's words."""
        from fastapi import HTTPException

        from app.db import SessionLocal
        from app.models import Account
        from app.services import ai, diary, settings_service, vault
        from app.vendor.nexki import AiRefused

        self._note(role, text)
        account_id = self.ids[role]
        with SessionLocal() as db:
            settings_service.save(db, {"ai_auto_allowed": True})
            account = db.get(Account, account_id)
            notes = diary.list_notes(db, account_id, vault.dek_for(account_id), DAY)
            try:
                return ai.formulate(db, account_id, True, notes, diary.zone_of(account), "short", automatic=True)
            except HTTPException as refused:
                code = refused.detail["code"] if isinstance(refused.detail, dict) else ""
                raise AiRefused({v: k for k, v in ai.OLD_CODES.items()}.get(code, code)) from refused

    def _set(self, role: str, **values: Any) -> None:
        from app.db import SessionLocal
        from app.models import Account

        with SessionLocal() as db:
            row = db.get(Account, self.ids[role])
            for name, value in values.items():
                setattr(row, name, value)
            db.commit()

    def take_ai(self, role: str) -> None:
        self._set(role, ai_allowed=False)

    def give_ai(self, role: str) -> None:
        self._set(role, ai_allowed=True)

    def shut_out(self, role: str) -> None:
        from datetime import UTC, datetime

        self._set(role, blocked_at=datetime.now(UTC))

    def let_in(self, role: str) -> None:
        self._set(role, blocked_at=None)

    def dump(self) -> str:
        import sqlite3

        from app.config import get_settings

        connection = sqlite3.connect(get_settings().database_path)
        try:
            return "\n".join(connection.iterdump())
        finally:
            connection.close()
